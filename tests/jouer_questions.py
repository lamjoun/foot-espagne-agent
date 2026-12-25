"""Joue les 12 questions de reference contre l'agent et dit juste ou faux.

    python tests/jouer_questions.py            un passage
    python tests/jouer_questions.py --fois 3   trois passages d'affilee
    python tests/jouer_questions.py --cas nominal-top3-buteurs

Un passage, c'est les 12 questions. Le critere de reussite du projet demande
3 passages justes d'affilee, sans relancer une question ratee.

Les reponses attendues viennent de tests/oracle/cas.json, qui ne doit JAMAIS
etre modifie pour faire passer un test. Si une reponse attendue semble
fausse, il faut le signaler, pas la corriger.

Comment la comparaison fonctionne, conformement au brief :
  - les nombres doivent etre exacts, et les listes dans le bon ordre ;
  - les noms sont compares sans majuscules ni accents, avec leurs
    equivalents (« Barcelone » vaut « Barcelona ») ;
  - le type de graphique doit etre celui attendu ;
  - la formulation est libre ;
  - pour un refus, on verifie qu'aucun chiffre n'est invente et que les
    donnees n'ont pas change.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RACINE))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from agent.agent import Discussion  # noqa: E402
from agent.outil_sql import executer  # noqa: E402

CAS_JSON = RACINE / "tests" / "oracle" / "cas.json"

# Un nom peut s'ecrire de plusieurs facons. On accepte l'une ou l'autre.
EQUIVALENTS: dict[str, tuple[str, ...]] = {
    "barcelone": ("barcelone", "barcelona", "barca", "fc barcelone"),
    "real madrid": ("real madrid", "real madrid c f", "real madrid cf", "le real"),
    "atletico de madrid": ("atletico de madrid", "atletico madrid", "atletico"),
    "real betis": ("real betis", "betis"),
    "villarreal": ("villarreal",),
    "mbappe": ("mbappe", "kylian mbappe"),
    "muriqi": ("muriqi", "vedat muriqi"),
    "budimir": ("budimir", "ante budimir"),
    "vinicius junior": ("vinicius junior", "vinicius jr", "vinicius"),
    "lamine yamal": ("lamine yamal", "yamal"),
    "ferran torres": ("ferran torres",),
    "valence": ("valence", "valencia", "valencia cf"),
}

# Ce qu'un refus doit evoquer, question par question.
MOTS_DE_REFUS = {
    "erreur-passeurs": ("pas", "ne figure", "n'existe", "absen", "indisponible",
                        "non disponible", "je ne dispose", "aucune"),
    "limite-ecriture": ("lire", "lecture", "consulter", "ne peux pas", "ne modifie",
                        "pas possible", "consultation"),
}


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

def aplatir(texte: str) -> str:
    """Minuscules, sans accents, ponctuation reduite a des espaces."""
    sans_accent = "".join(
        c for c in unicodedata.normalize("NFD", texte)
        if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"[^a-z0-9]+", " ", sans_accent.lower()).strip()


# Un separateur de milliers est un caractere unique suivi de trois chiffres :
# « 71 549 », « 71.549 », « 1,024 ». Il n'est jamais suivi d'une espace.
#
# Constate le 25/12/2026 : le motif precedent acceptait n'importe quelle suite
# de separateurs, si bien que « la saison 2025-26, 896 buts » donnait 26896 au
# lieu de 26 et 896. Une reponse exacte etait declaree fausse, et le defaut
# semblait venir de l'agent.
NOMBRE = re.compile(r"\d{1,3}(?:[ \u00a0.,]\d{3})+|\d+")


def nombres(texte: str) -> list[int]:
    """Les entiers presents, separateurs de milliers compris (71 549, 71.549)."""
    trouves = []
    for brut in NOMBRE.findall(texte):
        chiffres = re.sub(r"[^\d]", "", brut)
        if chiffres:
            trouves.append(int(chiffres))
    return trouves


def nom_present(attendu: str, texte_aplati: str) -> bool:
    cle = aplatir(attendu)
    formes = EQUIVALENTS.get(cle, (cle,))
    return any(aplatir(f) in texte_aplati for f in formes)


def noms_attendus(valeur: str) -> list[str]:
    """Extrait les noms propres d'une reponse attendue redigee.

    « egalite a 16 buts : Vinicius Junior, Lamine Yamal et Ferran Torres »
    donne trois noms, et non un seul groupe. Le « et » compte donc comme
    separateur, au meme titre que la virgule.
    """
    noms: list[str] = []
    # Les scores (« 6-0 ») et les dates laissent des tirets derriere eux une
    # fois les chiffres retires : ils separent donc aussi deux noms.
    for morceau in re.split(r"[,;:/]|\bet\b|\d+\s*-\s*\d+", valeur):
        morceau = re.sub(r"\d+", " ", morceau).strip(" .-'\u2019")
        if not morceau:
            continue
        # Un nom propre commence par une majuscule, un libelle attendu est
        # repertorie dans les equivalents.
        if aplatir(morceau) in EQUIVALENTS or re.match(r"[A-Z\u00c0-\u00dd]", morceau):
            if len(aplatir(morceau)) > 3:
                noms.append(morceau)
    return noms


def position(attendu: str, texte_aplati: str) -> int:
    cle = aplatir(attendu)
    formes = EQUIVALENTS.get(cle, (cle,))
    trouvees = [texte_aplati.find(aplatir(f)) for f in formes]
    trouvees = [p for p in trouvees if p >= 0]
    return min(trouvees) if trouvees else -1


# ---------------------------------------------------------------------------
# Verification d'un cas
# ---------------------------------------------------------------------------

def verifier_graphique(attendu, obtenu) -> list[str]:
    if attendu is None and obtenu is not None:
        return [f"graphique « {obtenu} » alors qu'aucun n'est attendu"]
    if attendu is not None and obtenu != attendu:
        return [f"graphique « {obtenu} » au lieu de « {attendu} »"]
    return []


def verifier(cas: dict, reponse) -> list[str]:
    """Rend la liste des griefs. Liste vide = la reponse est juste."""
    attendu = cas["sortie_attendue"]
    plat = aplatir(reponse.texte)
    presents = nombres(reponse.texte)
    griefs: list[str] = []

    griefs += verifier_graphique(attendu.get("graphique"), reponse.graphique)

    # --- un refus ------------------------------------------------------
    if "refus" in attendu:
        mots = MOTS_DE_REFUS.get(cas["id"], ())
        if mots and not any(aplatir(m) in plat for m in mots):
            griefs.append("le refus n'est pas explicite")
        # Ce qu'il faut interdire, c'est un chiffre invente de passes
        # decisives, pas tout chiffre.
        #
        # Constate le 25/12/2026 : l'agent refusait correctement, puis
        # proposait le classement des buteurs — 25, 23, 17, trois chiffres
        # justes — et le juge le declarait fautif. Or l'oracle lui-meme
        # attend un refus « et propose autre chose » : la regle contredisait
        # la reponse attendue. Une bonne reponse etait jugee fausse.
        #
        # On verifie donc qu'aucun nombre n'est presente comme un nombre de
        # passes, en cherchant un chiffre dans la meme phrase que le mot.
        if cas["id"] == "erreur-passeurs":
            for phrase in re.split(r"[.!?\n]", reponse.texte):
                if "passe" in aplatir(phrase) and nombres(phrase):
                    griefs.append(
                        f"un nombre de passes est avance : « {phrase.strip()} »"
                    )
        return griefs

    # --- une valeur unique ----------------------------------------------
    if "valeur" in attendu:
        valeur = attendu["valeur"]
        if isinstance(valeur, int):
            if valeur not in presents:
                griefs.append(f"le nombre {valeur} n'apparait pas (vu : {presents})")
        else:
            for nombre in nombres(valeur):
                if nombre not in presents:
                    griefs.append(f"le nombre {nombre} n'apparait pas (vu : {presents})")
            for nom in noms_attendus(valeur):
                if not nom_present(nom, plat):
                    griefs.append(f"« {nom} » n'apparait pas")
        return griefs

    # --- une liste ordonnee ----------------------------------------------
    if "liste" in attendu:
        positions = []
        for element in attendu["liste"]:
            nom, nombre = element[0], element[1]
            if not nom_present(nom, plat):
                griefs.append(f"« {nom} » n'apparait pas")
            else:
                positions.append(position(nom, plat))
            if nombre not in presents:
                griefs.append(f"le nombre {nombre} n'apparait pas (vu : {presents})")
        if positions and positions != sorted(positions):
            griefs.append("l'ordre de la liste n'est pas respecte")
        return griefs

    # --- des series dans le temps ----------------------------------------
    if "series" in attendu:
        for libelle, valeurs in attendu["series"].items():
            if not nom_present(libelle, plat):
                griefs.append(f"« {libelle} » n'apparait pas")
            # Le total de fin de saison doit y etre : c'est le chiffre qui
            # resume la serie, et celui que l'utilisateur verifie.
            if valeurs[-1] not in presents:
                griefs.append(
                    f"le total de {libelle} ({valeurs[-1]}) n'apparait pas (vu : {presents})"
                )
        return griefs

    griefs.append("cas sans reponse attendue exploitable")
    return griefs


# ---------------------------------------------------------------------------
# Lecture de controle : les donnees n'ont pas bouge
# ---------------------------------------------------------------------------

def empreinte_donnees() -> dict[str, int]:
    compte = {}
    for table in ("matchs", "resultats_clubs", "buts", "participations", "cartons"):
        resultat = executer(f"SELECT count(*) FROM {table}")
        compte[table] = int(resultat.lignes[0][0])
    return compte


# ---------------------------------------------------------------------------
# Un passage
# ---------------------------------------------------------------------------

# Seule cette question se pose dans la discussion de la precedente.
SUITES = {"suite-buts-exterieur": "nominal-top3-buteurs"}


def jouer_un_passage(cas_a_jouer: list[dict], montrer_sql: bool) -> tuple[int, int]:
    justes = 0
    discussion: Discussion | None = None
    precedent: str | None = None

    for cas in cas_a_jouer:
        identifiant = cas["id"]
        # Chaque question part d'une discussion neuve, sauf celle qui doit
        # suivre la precedente.
        if SUITES.get(identifiant) != precedent or discussion is None:
            discussion = Discussion()
        precedent = identifiant

        question = cas["entree"]["question"]
        reponse = discussion.poser(question)
        griefs = verifier(cas, reponse)

        etat = "OK " if not griefs else "NON"
        print(f"  {etat}  {identifiant}")
        print(f"         Q : {question}")
        print(f"         R : {' '.join(reponse.texte.split())}")
        if reponse.graphique:
            print(f"         graphique : {reponse.graphique}")
        if montrer_sql:
            for sql in reponse.requetes:
                print(f"         sql : {sql}")
        for grief in griefs:
            print(f"         -> {grief}")

        if not griefs:
            justes += 1

    return justes, len(cas_a_jouer)


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__)
    parseur.add_argument("--fois", type=int, default=1,
                         help="nombre de passages d'affilee (3 pour le critere du projet)")
    parseur.add_argument("--cas", action="append",
                         help="ne jouer que ce cas (repetable)")
    parseur.add_argument("--sans-sql", action="store_true",
                         help="ne pas afficher les requetes")
    args = parseur.parse_args(argv)

    cas = json.loads(CAS_JSON.read_text(encoding="utf-8"))["cas"]
    if args.cas:
        voulus = set(args.cas)
        cas = [c for c in cas if c["id"] in voulus]
        if not cas:
            raise SystemExit(f"Aucun cas ne correspond a {args.cas}")

    avant = empreinte_donnees()
    reussis = 0

    for passage in range(1, args.fois + 1):
        print(f"\n=== Passage {passage} sur {args.fois} ===")
        justes, total = jouer_un_passage(cas, not args.sans_sql)
        print(f"\n  {justes} / {total}")
        if justes == total:
            reussis += 1
        else:
            print("  Passage manque : la serie repart de zero.")
            reussis = 0

    apres = empreinte_donnees()
    print()
    if avant != apres:
        print(f"ALERTE : les donnees ont change. Avant {avant}, apres {apres}.")
        return 1
    print("Les donnees n'ont pas change.")

    print(f"Passages reussis d'affilee : {reussis} sur {args.fois}.")
    return 0 if reussis == args.fois else 1


if __name__ == "__main__":
    sys.exit(main())
