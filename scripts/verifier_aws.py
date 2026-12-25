"""Verifie sur AWS la demo deployee, de bout en bout.

    python -m scripts.verifier_aws

Etapes, dans l'ordre ou l'infrastructure les rend possibles :

  1. les 5 fichiers CSV sont dans le seau S3 ;
  2. les 5 tables Glue existent avec les colonnes attendues, et Athena les
     lit toutes (COUNT(*) egal au nombre de lignes du CSV local) ;
  3. le runtime AgentCore et son point d'entree sont READY ;
  4. la page repond : /api/plafond annonce Athena, plafond 50, compteur lisible ;
  5. une question de reference de l'oracle (tests/oracle/cas.json, jamais
     modifie) est posee par la page : page -> AgentCore (SigV4) -> modele
     DeepSeek -> outil SQL sur Athena -> reponse. Le nombre attendu doit
     figurer dans la reponse, et le compteur du jour avoir augmente de 1
     (ce qui verifie aussi le verrou optimiste S3 du plafond).

Cette verification consomme une question du plafond quotidien.
"""

from __future__ import annotations

import csv
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

NOM = "foot-espagne-agent"
REGION = "eu-west-3"
BASE_GLUE = "foot_espagne_agent"
GROUPE_ATHENA = "foot-espagne-agent"
RUNTIME = "foot_espagne_agent"
# Le point d'entree cree par AgentCore lui-meme, qui suit la derniere
# version du runtime. Nous n'en declarons plus d'autre : voir agent.tf.
POINT_ENTREE = "DEFAULT"

RACINE = Path(__file__).resolve().parents[1]
TABLES_JSON = RACINE / "infra" / "demo" / "tables.json"
DOSSIER_TABLES = RACINE / "data" / "tables"
CAS_ORACLE = RACINE / "tests" / "oracle" / "cas.json"
CAS_QUESTION = "nominal-buts-mbappe"


class EchecVerification(Exception):
    """Un resultat d'AWS n'est pas celui attendu."""


# ---------------------------------------------------------------------------
# Fonctions pures, testees sans AWS
# ---------------------------------------------------------------------------

def lignes_csv(chemin: Path) -> int:
    """Nombre de lignes de donnees (en-tete exclue) d'un CSV en point-virgule."""
    with chemin.open(encoding="utf-8", newline="") as fichier:
        lecteur = csv.reader(fichier, delimiter=";")
        lignes = [ligne for ligne in lecteur if ligne]
    if not lignes:
        raise EchecVerification(f"{chemin.name} est vide.")
    return len(lignes) - 1


def tables_attendues(chemin: Path = TABLES_JSON) -> dict[str, list[list[str]]]:
    """Les tables de la demo, avec leurs colonnes [nom, type], depuis tables.json."""
    return json.loads(chemin.read_text(encoding="utf-8"))


def lire_evenements_sse(lignes: Iterable[str]) -> Iterator[dict[str, Any]]:
    """Extrait les evenements AG-UI d'un flux SSE (`data: {...}`)."""
    for ligne in lignes:
        ligne = ligne.strip()
        if not ligne.startswith("data:"):
            continue
        charge = ligne[len("data:"):].strip()
        if not charge:
            continue
        try:
            evenement = json.loads(charge)
        except json.JSONDecodeError:
            continue
        if isinstance(evenement, dict):
            yield evenement


def texte_des_evenements(evenements: Iterable[dict[str, Any]]) -> str:
    """Le texte repondu, assemble depuis les evenements AG-UI.

    Leve EchecVerification sur un RUN_ERROR : une erreur du modele ou de
    l'outil ne doit jamais passer pour une reponse.
    """
    morceaux: list[str] = []
    for evenement in evenements:
        genre = evenement.get("type")
        if genre == "TEXT_MESSAGE_CONTENT":
            morceaux.append(str(evenement.get("delta", "")))
        elif genre == "TEXT_MESSAGE_CHUNK":
            delta = evenement.get("delta")
            if isinstance(delta, str):
                morceaux.append(delta)
        elif genre == "RUN_ERROR":
            raise EchecVerification(
                f"l'agent a repondu RUN_ERROR : {evenement.get('message')}"
            )
    return "".join(morceaux)


def nombres(texte: str) -> list[int]:
    """Les entiers presents dans un texte (separateurs de milliers compris)."""
    trouves: list[int] = []
    for brut in re.findall(r"\d[\d\s\u202f\u00a0.,]*\d|\d", texte):
        chiffres = re.sub(r"[^\d]", "", brut)
        if chiffres:
            trouves.append(int(chiffres))
    return trouves


def valeur_attendue(cas: str, chemin: Path = CAS_ORACLE) -> int:
    """La valeur attendue d'un cas de l'oracle."""
    donnees = json.loads(chemin.read_text(encoding="utf-8"))
    for entree in donnees.get("cas", []):
        if entree.get("id") == cas:
            sortie = entree.get("sortie_attendue", {})
            if "valeur" not in sortie:
                raise EchecVerification(f"cas {cas} sans valeur attendue.")
            return int(sortie["valeur"])
    raise EchecVerification(f"cas {cas} introuvable dans l'oracle.")


def corps_question(question: str, thread_id: str) -> dict[str, Any]:
    """Enveloppe attendue par POST /api/copilotkit (mode une seule route)."""
    return {
        "method": "agent/run",
        "params": {"agentId": "api"},
        "body": {
            "threadId": thread_id,
            "runId": str(uuid.uuid4()),
            "state": {},
            "messages": [
                {
                    "id": str(uuid.uuid4()),
                    "role": "user",
                    "content": question,
                }
            ],
            "tools": [],
            "context": [],
            "forwardedProps": {},
        },
    }


def executer_athena(
    athena: Any,
    sql: str,
    groupe: str = GROUPE_ATHENA,
    base: str = BASE_GLUE,
    attendre: Callable[[float], None] = time.sleep,
    essais: int = 90,
    delai: float = 2.0,
) -> list[list[str]]:
    """Lance une requete Athena, attend son resultat et rend les lignes."""
    execution = athena.start_query_execution(
        QueryString=sql,
        QueryExecutionContext={"Database": base},
        WorkGroup=groupe,
    )["QueryExecutionId"]

    for _ in range(essais):
        etat = athena.get_query_execution(QueryExecutionId=execution)[
            "QueryExecution"
        ]["Status"]
        if etat["State"] == "SUCCEEDED":
            resultat = athena.get_query_results(QueryExecutionId=execution)
            lignes = resultat["ResultSet"]["Rows"]
            # La premiere ligne est l'en-tete (VarCharValue des noms de colonnes).
            return [
                [cellule.get("VarCharValue", "") for cellule in ligne["Data"]]
                for ligne in lignes[1:]
            ]
        if etat["State"] in ("FAILED", "CANCELLED"):
            raise EchecVerification(
                f"Athena {etat['State']} pour « {sql} » : "
                f"{etat.get('StateChangeReason', 'sans motif')}"
            )
        attendre(delai)
    raise EchecVerification(f"Athena n'a pas fini en {essais * delai:.0f} s : {sql}")


# ---------------------------------------------------------------------------
# Etapes sur AWS
# ---------------------------------------------------------------------------

def verifier_objets_s3(s3: Any, seau: str, tables: dict[str, Any]) -> None:
    for nom in tables:
        cle = f"tables/{nom}/{nom}.csv"
        try:
            entete = s3.head_object(Bucket=seau, Key=cle)
        except Exception as erreur:  # noqa: BLE001
            raise EchecVerification(f"s3://{seau}/{cle} introuvable : {erreur}") from erreur
        if entete.get("ContentLength", 0) <= 0:
            raise EchecVerification(f"s3://{seau}/{cle} est vide.")
    print(f"  S3 : {len(tables)} fichiers CSV presents dans {seau}")


def verifier_tables_glue(glue: Any, tables: dict[str, Any]) -> None:
    for nom, specification in tables.items():
        try:
            table = glue.get_table(DatabaseName=BASE_GLUE, Name=nom)["Table"]
        except Exception as erreur:  # noqa: BLE001
            raise EchecVerification(f"table Glue {BASE_GLUE}.{nom} absente : {erreur}") from erreur
        attendues = [colonne[0] for colonne in specification["colonnes"]]
        # Les colonnes sont sous StorageDescriptor, pas a la racine de la
        # table. Elles etaient lues par table.get("Columns", []), qui rendait
        # une liste vide sans rien signaler : le defaut ressemblait alors a
        # une table mal creee, alors que l'infrastructure etait correcte.
        # D'ou l'acces direct, qui echoue franchement si la forme change.
        obtenues = [
            colonne["Name"] for colonne in table["StorageDescriptor"]["Columns"]
        ]
        if obtenues != attendues:
            raise EchecVerification(
                f"colonnes de {nom} : {obtenues} au lieu de {attendues}"
            )
    print(f"  Glue : {len(tables)} tables conformes dans {BASE_GLUE}")


def verifier_athena(athena: Any, tables: dict[str, Any]) -> None:
    for nom in tables:
        local = lignes_csv(DOSSIER_TABLES / f"{nom}.csv")
        lignes = executer_athena(athena, f"SELECT COUNT(*) FROM {nom}")
        try:
            distant = int(lignes[0][0])
        except (IndexError, ValueError) as erreur:
            raise EchecVerification(f"COUNT(*) illisible pour {nom} : {lignes}") from erreur
        if distant != local:
            raise EchecVerification(
                f"{nom} : {distant} lignes dans Athena, {local} dans le CSV local"
            )
        print(f"  Athena : {nom} = {distant} lignes")


def _tous(methode: Any, items: str, **params: Any) -> list[dict[str, Any]]:
    """Rassemble toutes les pages d'une liste AgentCore (jeton nextToken)."""
    resultats: list[dict[str, Any]] = []
    jeton: str | None = None
    while True:
        appel = dict(params)
        if jeton:
            appel["nextToken"] = jeton
        reponse = methode(**appel)
        resultats.extend(reponse.get(items, []))
        jeton = reponse.get("nextToken")
        if not jeton:
            return resultats


def attendre_agentcore(
    controleur: Any,
    attendre: Callable[[float], None] = time.sleep,
    essais: int = 45,
    delai: float = 10.0,
) -> str:
    """Attend que le runtime et son point d'entree soient READY ; rend le runtime."""
    dernier = "runtime introuvable"
    for _ in range(essais):
        runtime = None
        try:
            runtimes = _tous(controleur.list_agent_runtimes, "agentRuntimes")
            runtime = next(
                (r for r in runtimes if r.get("agentRuntimeName") == RUNTIME), None
            )
            if runtime is None:
                dernier = f"runtime {RUNTIME} introuvable"
        except Exception as erreur:  # noqa: BLE001
            dernier = f"list_agent_runtimes : {erreur}"

        if runtime is not None:
            statut = runtime.get("status")
            if statut in ("CREATE_FAILED", "UPDATE_FAILED", "DELETE_FAILED"):
                raise EchecVerification(
                    f"runtime {RUNTIME} en echec : {statut}"
                )
            if statut == "READY":
                identifiant = runtime["agentRuntimeId"]
                try:
                    endpoints = _tous(
                        controleur.list_agent_runtime_endpoints,
                        "runtimeEndpoints",
                        agentRuntimeId=identifiant,
                    )
                except Exception as erreur:  # noqa: BLE001
                    dernier = f"list_agent_runtime_endpoints : {erreur}"
                    attendre(delai)
                    continue
                point = next(
                    (e for e in endpoints if e.get("name") == POINT_ENTREE), None
                )
                if point is None:
                    dernier = f"point d'entree {POINT_ENTREE} introuvable"
                elif point.get("status") in (
                    "CREATE_FAILED",
                    "UPDATE_FAILED",
                    "DELETE_FAILED",
                ):
                    raise EchecVerification(
                        f"point d'entree {POINT_ENTREE} en echec : {point.get('status')}"
                    )
                elif point.get("status") == "READY":
                    print(f"  AgentCore : runtime et point d'entree READY ({RUNTIME})")
                    return identifiant
                else:
                    dernier = f"point d'entree {point.get('status')}"
            else:
                dernier = f"runtime {statut}"
        attendre(delai)
    raise EchecVerification(
        f"AgentCore n'est pas pret apres {essais * delai:.0f} s ({dernier})."
    )


def _lire_url(adresse: str, tentatives: int = 6, delai: float = 5.0) -> tuple[str, bytes]:
    """Lit une URL de la page, en retentant au demarrage a froid ou a la propagation."""
    derniere = "inconnue"
    for essai in range(tentatives):
        try:
            with urllib.request.urlopen(adresse, timeout=30) as reponse:
                return reponse.headers.get("content-type", ""), reponse.read()
        except urllib.error.HTTPError as erreur:
            detail = erreur.read().decode("utf-8", errors="replace")[:200]
            derniere = f"HTTP {erreur.code} {detail}"
        except Exception as erreur:  # noqa: BLE001
            derniere = f"{type(erreur).__name__} {erreur}"
        if essai + 1 < tentatives:
            time.sleep(delai)
    raise EchecVerification(f"{adresse} injoignable ({derniere}).")


def lire_plafond(url_page: str) -> dict[str, Any]:
    adresse = f"{url_page.rstrip('/')}/api/plafond"
    _, brut = _lire_url(adresse)
    try:
        corps = json.loads(brut.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as erreur:
        raise EchecVerification(f"{adresse} : reponse illisible ({erreur})") from erreur
    if not isinstance(corps, dict):
        raise EchecVerification(f"{adresse} : reponse inattendue {corps!r}")
    if (
        corps.get("moteur") != "Athena"
        or corps.get("plafond") != 50
        or not isinstance(corps.get("utilisees"), int)
    ):
        raise EchecVerification(f"{adresse} : etat inattendu {corps!r}")
    return corps


def poser_question(url_page: str, question: str, timeout: float = 180.0) -> str:
    """Pose une question par la page et rend le texte repondu."""
    adresse = f"{url_page.rstrip('/')}/api/copilotkit"
    corps = json.dumps(corps_question(question, str(uuid.uuid4()))).encode("utf-8")
    requete = urllib.request.Request(
        adresse,
        data=corps,
        headers={
            "content-type": "application/json",
            "accept": "text/event-stream",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(requete, timeout=timeout) as reponse:
            if reponse.status != 200:
                raise EchecVerification(f"{adresse} : HTTP {reponse.status}")
            lignes = (
                ligne.decode("utf-8", errors="replace")
                for ligne in iter(lambda: reponse.readline(), b"")
            )
            evenements = lire_evenements_sse(lignes)
            return texte_des_evenements(evenements)
    except urllib.error.HTTPError as erreur:
        detail = erreur.read().decode("utf-8", errors="replace")[:400]
        raise EchecVerification(f"{adresse} : HTTP {erreur.code} {detail}") from erreur
    except EchecVerification:
        raise
    except Exception as erreur:  # noqa: BLE001
        raise EchecVerification(f"{adresse} : {type(erreur).__name__} {erreur}") from erreur


# Un navigateur ouvre environ six demandes simultanees par serveur.
PARALLELISME_NAVIGATEUR = 6


def ressources_statiques(html: str, limite: int = 30) -> list[str]:
    """Les fichiers /_next/... cites par la page, dans l'ordre d'apparition."""
    vues: list[str] = []
    # La page embarque aussi du JSON echappe : sans exclure la barre inverse,
    # on recoltait des chemins finissant par « \ », que le serveur refuse
    # en 400 - un faux defaut qui masquerait le vrai.
    for chemin in re.findall(r'["\(](/_next/[^"\')\s\\]+)', html):
        if chemin not in vues:
            vues.append(chemin)
        if len(vues) >= limite:
            break
    return vues


def verifier_chargement_navigateur(url_page: str, html: str) -> None:
    """Charge les fichiers statiques en parallele, comme le ferait un navigateur.

    Defaut constate le 25/12/2026 : la Lambda de la page sert aussi les
    morceaux de JavaScript de Next, une invocation chacun. Avec une
    concurrence reservee trop basse, le HTML arrivait bien - donc tous les
    controles passaient - mais le navigateur recevait des « 429 Too Many
    Requests » et la page restait inerte. Une verification qui demande ses
    fichiers un par un ne voit jamais ce defaut : il faut les demander
    ensemble.
    """
    chemins = ressources_statiques(html)
    if not chemins:
        raise EchecVerification("la page ne cite aucun fichier /_next/ : HTML inattendu.")

    base = url_page.rstrip("/")

    def charger(chemin: str) -> tuple[str, int, str]:
        try:
            with urllib.request.urlopen(base + chemin, timeout=30) as reponse:
                reponse.read()
                return chemin, reponse.status, ""
        except urllib.error.HTTPError as erreur:
            return chemin, erreur.code, erreur.reason or ""
        except Exception as erreur:  # noqa: BLE001
            return chemin, 0, f"{type(erreur).__name__} {erreur}"

    # Six demandes de front : ce que fait un navigateur par serveur, et non
    # les trente d'un coup - une rafale plus brutale que la realite ferait
    # echouer un deploiement parfaitement utilisable.
    with ThreadPoolExecutor(max_workers=PARALLELISME_NAVIGATEUR) as grappe:
        resultats = list(grappe.map(charger, chemins))

    fautifs = [(c, code, motif) for c, code, motif in resultats if code != 200]
    if fautifs:
        detail = ", ".join(f"{c} -> {code} {motif}".strip() for c, code, motif in fautifs[:5])
        raise EchecVerification(
            f"{len(fautifs)} fichier(s) statique(s) sur {len(chemins)} ne se chargent pas "
            f"en parallele : {detail}. Un 429 signale une concurrence reservee trop basse "
            f"(var.concurrence_page)."
        )
    print(f"  Page : {len(chemins)} fichiers statiques charges en parallele, sans refus")


def code_http(adresse: str, donnees: bytes | None = None) -> int:
    """Le code rendu par une adresse, sans lever sur un 4xx."""
    requete = urllib.request.Request(
        adresse,
        data=donnees,
        headers={"content-type": "application/json"} if donnees else {},
    )
    try:
        with urllib.request.urlopen(requete, timeout=30) as reponse:
            return int(reponse.status)
    except urllib.error.HTTPError as erreur:
        return int(erreur.code)


def lire_config_cognito(url_page: str) -> dict[str, Any] | None:
    """La configuration annoncee par la page, ou None si elle est ouverte."""
    try:
        _, brut = _lire_url(f"{url_page.rstrip('/')}/api/config")
        corps = json.loads(brut.decode("utf-8"))
    except (EchecVerification, UnicodeDecodeError, json.JSONDecodeError):
        return None
    valeur = corps.get("cognito") if isinstance(corps, dict) else None
    return valeur if isinstance(valeur, dict) else None


def verifier_page_fermee(url_page: str, cognito: dict[str, Any]) -> None:
    """Phase 2 : la page se charge, mais ses routes refusent sans jeton.

    Le bout en bout avec une vraie question n'est plus possible ici : il
    faudrait un compte et son mot de passe dans le depot, ce qui reviendrait
    a publier la cle de la maison pour verifier que la porte ferme. On
    verifie donc ce qui peut l'etre sans secret - la page s'affiche, elle
    annonce son pool, et ses deux routes refusent un visiteur sans jeton -
    et la question reelle se pose a la main, connecte, apres deploiement.
    """
    for champ in ("poolId", "clientId", "domaine"):
        if not cognito.get(champ):
            raise EchecVerification(f"/api/config n'annonce pas {champ} : {cognito!r}")
    print(f"  Page : connexion exigee, pool {cognito['poolId']}")

    base = url_page.rstrip("/")
    for chemin, donnees in (("/api/plafond", None), ("/api/copilotkit", b"{}")):
        code = code_http(base + chemin, donnees)
        if code != 401:
            raise EchecVerification(
                f"{chemin} repond {code} sans jeton, alors que Cognito est actif : "
                f"un 401 est attendu. La page laisse passer des inconnus."
            )
        print(f"  Page : {chemin} refuse sans jeton (401)")

    # Un jeton inventé ne doit pas davantage passer : c'est ce que faisait
    # la version precedente, qui se contentait de voir un en-tete.
    requete = urllib.request.Request(
        base + "/api/plafond",
        headers={"authorization": "Bearer pas.un.jeton"},
    )
    try:
        with urllib.request.urlopen(requete, timeout=30) as reponse:
            raise EchecVerification(
                f"/api/plafond accepte un jeton invente ({reponse.status})."
            )
    except urllib.error.HTTPError as erreur:
        if erreur.code != 401:
            raise EchecVerification(
                f"/api/plafond repond {erreur.code} a un jeton invente, 401 attendu."
            ) from erreur
    print("  Page : un jeton invente est refuse (401)")

    type_contenu, corps = _lire_url(base + "/")
    html = corps.decode("utf-8", errors="replace")
    if "text/html" not in type_contenu or len(html) < 500:
        raise EchecVerification("la page / ne rend pas un HTML utilisable.")
    verifier_chargement_navigateur(url_page, html)


def verifier_page(url_page: str, s3: Any, seau: str, nombre_attendu: int) -> None:
    """La page repond, l'agent derriere AgentCore repond juste, le compteur bouge."""
    cognito = lire_config_cognito(url_page)
    if cognito:
        verifier_page_fermee(url_page, cognito)
        return

    avant = lire_plafond(url_page)
    print(f"  Page : /api/plafond repond (Athena, {avant['utilisees']}/{avant['plafond']} aujourd'hui)")

    # La page elle-meme sert le HTML.
    type_contenu, corps = _lire_url(f"{url_page.rstrip('/')}/")
    html = corps.decode("utf-8", errors="replace")
    if "text/html" not in type_contenu:
        raise EchecVerification(f"la page / repond sans HTML ({type_contenu!r}).")
    if len(html) < 500:
        raise EchecVerification("la page / rend un HTML suspicieusement court.")

    verifier_chargement_navigateur(url_page, html)

    question = next(
        entree["entree"]["question"]
        for entree in json.loads(CAS_ORACLE.read_text(encoding="utf-8"))["cas"]
        if entree["id"] == CAS_QUESTION
    )
    print(f"  Question de reference : « {question} »")
    debut = time.monotonic()
    texte = poser_question(url_page, question)
    duree = time.monotonic() - debut
    if nombre_attendu not in nombres(texte):
        raise EchecVerification(
            f"reponse sans le nombre attendu ({nombre_attendu}) : {texte!r}"
        )
    print(
        f"  Reponse recue en {duree:.1f} s, valeur {nombre_attendu} presente : "
        f"{texte.strip()[:160]}"
    )

    # Au moins une question de plus, et non exactement une : le compteur est
    # partage: quelqu'un peut poser une question pendant la verification, et
    # un deploiement ne doit pas echouer pour ca (constate le 25/12/2026,
    # 8 -> 11 pendant une mesure de performance menee en parallele).
    apres = lire_plafond(url_page)
    if apres["utilisees"] < avant["utilisees"] + 1:
        raise EchecVerification(
            f"le compteur aurait du monter d'au moins un depuis "
            f"{avant['utilisees']}, il vaut {apres['utilisees']}"
        )
    # L'objet du jour existe dans le seau sous compteur/ (ecrit par compter()).
    trouves = s3.list_objects_v2(Bucket=seau, Prefix="compteur/").get("Contents", [])
    if not trouves:
        raise EchecVerification("aucun objet compteur/ dans le seau : le compteur n'est pas dans S3.")
    print(f"  Compteur : {apres['utilisees']}/{apres['plafond']} (objet S3 present)")


def main() -> int:
    try:
        import boto3
    except ImportError:
        print("boto3 est requis pour verifier AWS.")
        return 1

    def client(service: str) -> Any:
        return boto3.client(service, region_name=REGION)

    try:
        compte = client("sts").get_caller_identity()["Account"]
        seau = f"{NOM}-donnees-{compte}"
        tables = tables_attendues()

        print("1. Donnees dans S3")
        verifier_objets_s3(client("s3"), seau, tables)

        print("2. Catalogue Glue et lecture Athena")
        verifier_tables_glue(client("glue"), tables)
        verifier_athena(client("athena"), tables)

        print("3. Runtime AgentCore")
        attendre_agentcore(client("bedrock-agentcore-control"))

        print("4. Page et question de bout en bout")
        urls = client("lambda").list_function_url_configs(
            FunctionName=f"{NOM}-page"
        ).get("FunctionUrlConfigs", [])
        if not urls:
            raise EchecVerification(f"aucune URL pour la fonction {NOM}-page.")
        verifier_page(
            urls[0]["FunctionUrl"],
            client("s3"),
            seau,
            valeur_attendue(CAS_QUESTION),
        )
    except EchecVerification as erreur:
        print(f"\nECHEC : {erreur}")
        return 1
    except Exception as erreur:  # noqa: BLE001
        print(f"\nECHEC ({type(erreur).__name__}) : {erreur}")
        return 1

    print("\nVerification AWS terminee : tout est conforme.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
