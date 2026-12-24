"""Charge les 5 fichiers CSV dans la base PostgreSQL de mise au point.

    python donnees/charger_pg.py data/tables

La base locale sert a mettre au point l'agent sans attendre un deploiement.
Elle ne remplace jamais la validation sur AWS : voir docs/PILOTAGE.md, A5.

Connexion par les variables d'environnement habituelles de PostgreSQL :
PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD. Aucun parametre de connexion
n'est inscrit dans ce fichier, et aucun ne doit l'etre.

Les colonnes numeriques sont de vrais nombres et les dates de vraies dates :
c'est l'ecart E2 du brief, et c'est aussi ce qui rapproche le schema local
de celui d'Athena.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import psycopg

SCHEMA = """
DROP TABLE IF EXISTS cartons, participations, buts, resultats_clubs, matchs CASCADE;

CREATE TABLE matchs (
    match_id        integer PRIMARY KEY,
    date            date    NOT NULL,
    journee         integer NOT NULL,
    club_domicile   text    NOT NULL,
    club_exterieur  text    NOT NULL,
    buts_domicile   integer NOT NULL,
    buts_exterieur  integer NOT NULL,
    stade           text    NOT NULL,
    affluence       integer
);

CREATE TABLE resultats_clubs (
    match_id        integer NOT NULL REFERENCES matchs,
    club            text    NOT NULL,
    adversaire      text    NOT NULL,
    a_domicile      boolean NOT NULL,
    buts_marques    integer NOT NULL,
    buts_encaisses  integer NOT NULL,
    points          integer NOT NULL
);

CREATE TABLE buts (
    match_id        integer NOT NULL REFERENCES matchs,
    joueur          text    NOT NULL,
    club            text    NOT NULL,
    minute          integer NOT NULL,
    type            text    NOT NULL
);

CREATE TABLE participations (
    match_id        integer NOT NULL REFERENCES matchs,
    joueur          text    NOT NULL,
    club            text    NOT NULL,
    titulaire       boolean NOT NULL,
    minute_entree   integer NOT NULL,
    minute_sortie   integer
);

CREATE TABLE cartons (
    match_id        integer NOT NULL REFERENCES matchs,
    joueur          text    NOT NULL,
    club            text    NOT NULL,
    couleur         text    NOT NULL,
    minute          integer NOT NULL
);

CREATE INDEX ON resultats_clubs (club);
CREATE INDEX ON buts (joueur);
CREATE INDEX ON buts (club);
CREATE INDEX ON participations (joueur);
CREATE INDEX ON cartons (joueur);
"""

# L'ordre compte : matchs d'abord, les autres y font reference.
TABLES = ("matchs", "resultats_clubs", "buts", "participations", "cartons")

VOLUMES_ATTENDUS = {
    "matchs": 380,
    "resultats_clubs": 760,
    "buts": 1024,
    "participations": 11953,
    "cartons": 1759,
}


def dsn_depuis_environnement() -> str:
    manquantes = [
        v for v in ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD")
        if not os.environ.get(v)
    ]
    if manquantes:
        raise SystemExit(
            "Variables de connexion absentes : " + ", ".join(manquantes)
        )
    return (
        f"host={os.environ['PGHOST']} port={os.environ['PGPORT']} "
        f"dbname={os.environ['PGDATABASE']} user={os.environ['PGUSER']} "
        f"password={os.environ['PGPASSWORD']} connect_timeout=10"
    )


def charger(dossier: Path, lecteur: str | None) -> int:
    for nom in TABLES:
        if not (dossier / f"{nom}.csv").exists():
            raise SystemExit(f"Fichier introuvable : {dossier / (nom + '.csv')}")

    with psycopg.connect(dsn_depuis_environnement()) as cnx:
        with cnx.cursor() as cur:
            cur.execute(SCHEMA)

            for nom in TABLES:
                chemin = dossier / f"{nom}.csv"
                with chemin.open("r", encoding="utf-8", newline="") as f:
                    entete = f.readline().rstrip("\n").split(";")
                    colonnes = ", ".join(f'"{c}"' for c in entete)
                    requete = (
                        f"COPY {nom} ({colonnes}) FROM STDIN "
                        "WITH (FORMAT csv, DELIMITER ';', NULL '')"
                    )
                    with cur.copy(requete) as copie:
                        while bloc := f.read(1 << 20):
                            copie.write(bloc)
                print(f"  {nom:16} charge")

            # Le role de lecture doit pouvoir lire les tables qui viennent
            # d'etre creees : les droits par defaut ne couvrent que l'avenir
            # si le role existait deja, ce qui est le cas ici.
            if lecteur:
                cur.execute(
                    f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {lecteur}"
                )
                print(f"  droits de lecture accordes a {lecteur}")

        cnx.commit()

        print("\nVolumes charges")
        anomalies = []
        with cnx.cursor() as cur:
            for nom, attendu in VOLUMES_ATTENDUS.items():
                cur.execute(f"SELECT count(*) FROM {nom}")
                obtenu = cur.fetchone()[0]
                etat = "OK " if obtenu == attendu else "NON"
                print(f"  {etat}  {nom:16} {obtenu:>6}  (attendu {attendu})")
                if obtenu != attendu:
                    anomalies.append(nom)

    if anomalies:
        print(f"\n{len(anomalies)} table(s) au mauvais volume.")
        return 1
    print("\nChargement conforme.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description=__doc__)
    parseur.add_argument("dossier", type=Path, help="le dossier des 5 fichiers CSV")
    parseur.add_argument(
        "--role-lecteur", default=None,
        help="role auquel accorder la lecture apres chargement",
    )
    args = parseur.parse_args(argv)
    return charger(args.dossier, args.role_lecteur)


if __name__ == "__main__":
    sys.exit(main())
