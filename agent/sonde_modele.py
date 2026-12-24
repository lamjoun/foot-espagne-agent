"""Sonde : le modele repond-il, et sait-il appeler l'outil SQL ?

    python agent/sonde_modele.py

Ce n'est pas l'agent : c'est le plus petit essai qui prouve que la chaine
tient de bout en bout — modele, appel d'outil, requete SQL, reponse.
Elle sert a isoler une panne : si la sonde passe et que l'agent echoue,
le probleme est dans l'agent, pas dans la plomberie.

Le modele se choisit par la variable MODELE, lue par LiteLLM :
    deepseek/deepseek-chat                  mise au point, cout negligeable
    bedrock/eu.anthropic.claude-haiku-5-5   le modele de production

Le reste du code est identique dans les deux cas : c'est tout l'interet.
"""

from __future__ import annotations

import json
import os
import re
import sys

import psycopg
from litellm import completion

# Les reponses sont en francais : sans cela, une console Windows en cp1252
# fait echouer le simple fait de les afficher.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

MODELE = os.environ.get("MODELE", "deepseek/deepseek-flash")

DESCRIPTION_TABLES = """
Tu interroges une base de donnees du championnat d'Espagne 2025-26.
Ecris du SQL standard, compatible PostgreSQL et Trino.

matchs(match_id, date, journee, club_domicile, club_exterieur,
       buts_domicile, buts_exterieur, stade, affluence)
resultats_clubs(match_id, club, adversaire, a_domicile, buts_marques,
       buts_encaisses, points)
buts(match_id, joueur, club, minute, type)   type vaut 'jeu', 'penalty'
       ou 'contre son camp'
participations(match_id, joueur, club, titulaire, minute_entree, minute_sortie)
cartons(match_id, joueur, club, couleur, minute)   couleur vaut 'jaune',
       'rouge' ou 'second jaune'

Regles :
- un but contre son camp ne compte jamais pour le buteur ;
- les noms de joueurs sont ecrits de facon irreguliere (majuscules, accents) :
  compare avec lower(joueur) LIKE '%...%' sans accent ;
- n'utilise que SELECT.
"""

OUTILS = [{
    "type": "function",
    "function": {
        "name": "executer_sql",
        "description": "Execute une requete SELECT et rend les lignes trouvees.",
        "parameters": {
            "type": "object",
            "properties": {
                "sql": {"type": "string", "description": "la requete SELECT"},
            },
            "required": ["sql"],
        },
    },
}]

# Garde-fou minimal, remplace plus tard par l'outil complet de la tranche 3.
INTERDITS = re.compile(
    r"\b(insert|update|delete|drop|create|alter|truncate|grant|revoke|unload|copy)\b",
    re.IGNORECASE,
)


def dsn() -> str:
    manquantes = [
        v for v in ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD")
        if not os.environ.get(v)
    ]
    if manquantes:
        raise SystemExit("Variables de connexion absentes : " + ", ".join(manquantes))
    return (
        f"host={os.environ['PGHOST']} port={os.environ['PGPORT']} "
        f"dbname={os.environ['PGDATABASE']} user={os.environ['PGUSER']} "
        f"password={os.environ['PGPASSWORD']} connect_timeout=10"
    )


def executer_sql(sql: str) -> str:
    """Execute une lecture, et refuse tout le reste."""
    nettoye = sql.strip().rstrip(";")
    if ";" in nettoye:
        return "Refuse : une seule requete a la fois."
    if not nettoye.lower().lstrip("( ").startswith(("select", "with")):
        return "Refuse : seules les lectures sont permises."
    if INTERDITS.search(nettoye):
        return "Refuse : cette requete ne se contente pas de lire."

    with psycopg.connect(dsn()) as cnx, cnx.cursor() as cur:
        cur.execute(nettoye)
        colonnes = [d.name for d in cur.description]
        lignes = cur.fetchmany(50)
    return json.dumps(
        {"colonnes": colonnes, "lignes": [list(map(str, l)) for l in lignes]},
        ensure_ascii=False,
    )


def essai_1_le_modele_repond() -> bool:
    print(f"[1] Le modele repond ({MODELE})")
    try:
        r = completion(
            model=MODELE,
            messages=[{"role": "user",
                       "content": "Reponds exactement par le mot : BONJOUR"}],
            max_tokens=20,
        )
    except Exception as e:  # noqa: BLE001
        print(f"      ECHEC : {type(e).__name__}: {e}")
        return False

    texte = (r.choices[0].message.content or "").strip()
    usage = r.usage
    print(f"      reponse : {texte!r}")
    print(f"      jetons  : {usage.prompt_tokens} en entree, "
          f"{usage.completion_tokens} en sortie")
    return "BONJOUR" in texte.upper()


def essai_2_appel_outil() -> bool:
    question = "Combien de buts a marque Mbappe ?"
    print(f"\n[2] Appel d'outil et SQL\n      question : {question}")

    messages = [
        {"role": "system", "content": DESCRIPTION_TABLES},
        {"role": "user", "content": question},
    ]

    try:
        r = completion(model=MODELE, messages=messages, tools=OUTILS,
                       tool_choice="auto", max_tokens=500)
    except Exception as e:  # noqa: BLE001
        print(f"      ECHEC a l'appel du modele : {type(e).__name__}: {e}")
        return False

    message = r.choices[0].message
    appels = message.tool_calls or []
    if not appels:
        print(f"      ECHEC : aucun outil appele. Reponse : {message.content!r}")
        return False

    messages.append(message.model_dump())
    for appel in appels:
        arguments = json.loads(appel.function.arguments)
        sql = arguments.get("sql", "")
        print(f"      SQL     : {' '.join(sql.split())}")
        resultat = executer_sql(sql)
        print(f"      lignes  : {resultat}")
        messages.append({
            "role": "tool", "tool_call_id": appel.id,
            "name": appel.function.name, "content": resultat,
        })

    try:
        r2 = completion(model=MODELE, messages=messages, max_tokens=300)
    except Exception as e:  # noqa: BLE001
        print(f"      ECHEC a la redaction : {type(e).__name__}: {e}")
        return False

    reponse = (r2.choices[0].message.content or "").strip()
    print(f"      reponse : {reponse}")
    return "25" in reponse


def main() -> int:
    print(f"=== Sonde du modele : {MODELE} ===\n")
    ok1 = essai_1_le_modele_repond()
    ok2 = essai_2_appel_outil() if ok1 else False

    print()
    print(f"  essai 1, le modele repond ......... {'OK' if ok1 else 'ECHEC'}")
    print(f"  essai 2, outil SQL et bonne valeur  {'OK' if ok2 else 'ECHEC'}")
    print()
    if ok1 and ok2:
        print("La chaine tient : modele, appel d'outil, SQL, reponse.")
        return 0
    print("La chaine ne tient pas encore.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
