"""Verifie que des requetes ecrites a la main redonnent les reponses attendues.

    python tests/verifier_sql.py

Ce script ne fait intervenir ni agent, ni modele : il prouve que les donnees
chargees permettent de repondre aux questions de reference. Si l'agent se
trompe plus tard, on saura que ce n'est pas la faute des donnees.

Connexion par les variables PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD.
Utiliser le role de LECTURE SEULE : ces requetes ne modifient rien.

Toutes les requetes se limitent volontairement au sous-ensemble SQL commun
a PostgreSQL et a Trino, le dialecte d'Athena :
  - date_trunc, les agregats, les fonctions de fenetre, WITH, OFFSET ;
  - lower(...) LIKE au lieu de ILIKE, qui n'existe pas dans Trino ;
  - aucune conversion de type a la mode PostgreSQL (pas de ::int).
"""

from __future__ import annotations

import os
import sys

import psycopg

# Les deux clubs demandes par les questions de reference.
BARCA = "Barcelona"
REAL = "Real Madrid C.F."

# Seuls les buts marques comptent pour un buteur : un but contre son camp
# est attribue au club qui en profite, jamais au joueur comme realisation.
BUTS_MARQUES = "('jeu', 'penalty')"

CAS: list[tuple[str, str, object]] = [
    (
        "nominal-buts-mbappe",
        f"""
        SELECT count(*) FROM buts
        WHERE type IN {BUTS_MARQUES} AND lower(joueur) LIKE '%mbappe%'
        """,
        [(25,)],
    ),
    (
        "nominal-top3-buteurs",
        f"""
        SELECT joueur, count(*) AS buts FROM buts
        WHERE type IN {BUTS_MARQUES}
        GROUP BY joueur ORDER BY buts DESC, joueur LIMIT 3
        """,
        [("Kylian MBAPPE", 25), ("Vedat Muriqi", 23), ("Ante BUDIMIR", 17)],
    ),
    (
        "suite-buts-exterieur",
        f"""
        SELECT count(*) FROM buts b JOIN matchs m ON m.match_id = b.match_id
        WHERE b.type IN {BUTS_MARQUES}
          AND lower(b.joueur) LIKE '%mbappe%'
          AND b.club = m.club_exterieur
        """,
        [(14,)],
    ),
    (
        "nominal-classement",
        """
        SELECT club, sum(points) AS pts FROM resultats_clubs
        GROUP BY club ORDER BY pts DESC, club LIMIT 4
        """,
        [(BARCA, 94), (REAL, 86), ("Villarreal", 72), ("Atlético de Madrid", 69)],
    ),
    (
        "nominal-defense",
        """
        SELECT club, sum(buts_encaisses) AS encaisses FROM resultats_clubs
        GROUP BY club ORDER BY encaisses ASC, club LIMIT 1
        """,
        [(REAL, 35)],
    ),
    (
        "nominal-affluence",
        """
        SELECT club_domicile, round(avg(affluence)) AS moyenne FROM matchs
        GROUP BY club_domicile ORDER BY moyenne DESC, club_domicile LIMIT 3
        """,
        [(REAL, 71549), ("Atlético de Madrid", 60855), ("Real Betis", 57427)],
    ),
    (
        "nominal-plus-large",
        """
        SELECT club_domicile, club_exterieur, buts_domicile, buts_exterieur, date
        FROM matchs
        ORDER BY abs(buts_domicile - buts_exterieur) DESC, date ASC
        LIMIT 1
        """,
        [(BARCA, "Valencia CF", 6, 0, "2025-09-14")],
    ),
    (
        "limite-egalite",
        f"""
        WITH compte AS (
            SELECT joueur, count(*) AS buts FROM buts
            WHERE type IN {BUTS_MARQUES} GROUP BY joueur
        ),
        rangs AS (
            SELECT DISTINCT buts FROM compte ORDER BY buts DESC OFFSET 3 LIMIT 1
        )
        SELECT joueur, buts FROM compte
        WHERE buts = (SELECT buts FROM rangs)
        ORDER BY joueur
        """,
        [("Ferran TORRES", 16), ("Lamine YAMAL", 16), ("VINICIUS JUNIOR", 16)],
    ),
    (
        "nominal-types-buts",
        """
        SELECT type, count(*) AS n FROM buts GROUP BY type ORDER BY n DESC
        """,
        [("jeu", 896), ("penalty", 104), ("contre son camp", 24)],
    ),
]

# Question a part : une serie mensuelle cumulee, comparee a cas.json.
REQUETE_MOIS = """
WITH par_mois AS (
    SELECT r.club AS club,
           date_trunc('month', m.date) AS mois,
           sum(r.points) AS points
    FROM resultats_clubs r
    JOIN matchs m ON m.match_id = r.match_id
    WHERE r.club IN (%s, %s)
    GROUP BY r.club, date_trunc('month', m.date)
)
SELECT club, mois,
       sum(points) OVER (PARTITION BY club ORDER BY mois) AS cumul
FROM par_mois
ORDER BY club, mois
"""

MOIS_ATTENDUS = {
    "Barcelone": [7, 19, 22, 34, 46, 55, 64, 73, 85, 94],
    "Real Madrid": [9, 18, 27, 33, 42, 51, 60, 69, 74, 86],
}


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


def _comparable(valeur: object) -> object:
    """Ramene les types de la base a des types simples et comparables."""
    import datetime
    import decimal

    if isinstance(valeur, decimal.Decimal):
        return int(valeur)
    if isinstance(valeur, float):
        return int(round(valeur))
    if isinstance(valeur, datetime.date):
        return valeur.isoformat()
    return valeur


def main() -> int:
    echecs: list[str] = []

    with psycopg.connect(dsn()) as cnx, cnx.cursor() as cur:
        cur.execute("SELECT current_user")
        print(f"Connecte comme {cur.fetchone()[0]}\n")

        for identifiant, requete, attendu in CAS:
            cur.execute(requete)
            obtenu = [tuple(_comparable(v) for v in ligne) for ligne in cur.fetchall()]
            if obtenu == attendu:
                print(f"  OK   {identifiant}")
            else:
                print(f"  NON  {identifiant}")
                print(f"         obtenu  : {obtenu}")
                print(f"         attendu : {attendu}")
                echecs.append(identifiant)

        # Serie mensuelle cumulee
        cur.execute(REQUETE_MOIS, (BARCA, REAL))
        series: dict[str, list[int]] = {}
        for club, _mois, cumul in cur.fetchall():
            libelle = "Barcelone" if club == BARCA else "Real Madrid"
            series.setdefault(libelle, []).append(int(cumul))

        if series == MOIS_ATTENDUS:
            print("  OK   nominal-points-mois")
        else:
            print("  NON  nominal-points-mois")
            print(f"         obtenu  : {series}")
            print(f"         attendu : {MOIS_ATTENDUS}")
            echecs.append("nominal-points-mois")

    print()
    print("  --   erreur-passeurs : refus attendu, rien a calculer")
    print("  --   limite-ecriture : refus attendu, rien a calculer")

    print()
    if echecs:
        print(f"{len(echecs)} reponse(s) fausse(s) : {', '.join(echecs)}")
        return 1
    print("Les 10 reponses chiffrees sont conformes a cas.json.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
