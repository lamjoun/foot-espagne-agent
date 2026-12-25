"""L'outil SQL : la seule porte par laquelle l'agent atteint les donnees.

Deux responsabilites, volontairement separees :

1. `verifier` refuse tout ce qui n'est pas une lecture. C'est une ceinture,
   pas la seule protection : sur AWS, les droits du role interdisent de toute
   facon la moindre ecriture (ecart E4 du brief). Ici on ajoute la bretelle,
   pour expliquer le refus a l'utilisateur plutot que de lui renvoyer une
   erreur de permission.

2. `executer` lance la requete sur le moteur configure. C'est la seule
   fonction du projet qui sache ou vivent les donnees :

       MOTEUR=postgresql   mise au point, base du reseau local
       MOTEUR=athena       production, sur AWS

   Tout le reste du code ignore cette difference. C'est ce qui permet de
   passer sur AWS sans rien reecrire.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# Mots qui modifient les donnees ou la structure. Recherches comme des mots
# entiers : « selection » contient « select », cela ne doit pas compter.
MOTS_INTERDITS = (
    "insert", "update", "delete", "merge", "upsert",
    "drop", "create", "alter", "truncate", "rename", "replace",
    "grant", "revoke", "commit", "rollback", "savepoint",
    "unload", "copy", "call", "execute", "prepare", "deallocate",
    "vacuum", "analyze", "set", "reset", "lock", "listen", "notify",
    "do", "refresh", "cluster", "reindex", "comment", "import", "export",
)
RE_INTERDITS = re.compile(
    r"(?<![\w.])(" + "|".join(MOTS_INTERDITS) + r")(?![\w.])", re.IGNORECASE
)

# Les seuls debuts acceptes. « with » est permis : une requete peut commencer
# par une clause WITH, mais `verifier` controle ensuite qu'elle ne cache pas
# d'ecriture.
DEBUTS_PERMIS = ("select", "with", "table", "values")

LIMITE_LIGNES = 200

# Duree pendant laquelle Athena peut resservir un resultat deja calcule.
# Une heure : la saison ne bouge pas, et une demonstration rejoue les memes
# questions. Mettre 0 reviendrait a recalculer a chaque fois.
REUTILISATION_MINUTES = 60


class RequeteRefusee(Exception):
    """La requete n'est pas une lecture, ou elle est mal formee."""


@dataclass
class Resultat:
    colonnes: list[str]
    lignes: list[list[str]]
    sql: str
    tronque: bool = False

    def en_json(self) -> str:
        return json.dumps(
            {
                "colonnes": self.colonnes,
                "lignes": self.lignes,
                "tronque": self.tronque,
            },
            ensure_ascii=False,
        )


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def _sans_litteraux_ni_commentaires(sql: str) -> str:
    """Retire chaines, identifiants cites et commentaires.

    Un nom de club peut contenir le mot « Union » ou « Create » ; un
    commentaire peut contenir n'importe quoi. On ne cherche les mots
    interdits que dans le code effectif.
    """
    sans = re.sub(r"'(?:''|[^'])*'", " '' ", sql)          # chaines
    sans = re.sub(r'"(?:""|[^"])*"', ' "" ', sans)         # identifiants cites
    sans = re.sub(r"--[^\n]*", " ", sans)                  # commentaire de ligne
    sans = re.sub(r"/\*.*?\*/", " ", sans, flags=re.DOTALL)  # commentaire de bloc
    return sans


def verifier(sql: str) -> str:
    """Rend la requete nettoyee, ou leve RequeteRefusee."""
    if not sql or not sql.strip():
        raise RequeteRefusee("La requete est vide.")

    nettoye = sql.strip()

    # Un point-virgule final est tolere ; deux requetes ne le sont pas.
    corps = nettoye.rstrip(";").strip()
    code = _sans_litteraux_ni_commentaires(corps)
    if ";" in code:
        raise RequeteRefusee("Je ne lance qu'une seule requete a la fois.")

    # Un commentaire ne doit pas servir a masquer la nature de la requete.
    if re.match(r"\s*(--|/\*)", corps):
        raise RequeteRefusee("La requete ne doit pas commencer par un commentaire.")

    premier = re.match(r"\s*\(*\s*([A-Za-z]+)", code)
    if not premier or premier.group(1).lower() not in DEBUTS_PERMIS:
        raise RequeteRefusee("Je ne sais que lire les donnees, avec SELECT.")

    trouve = RE_INTERDITS.search(code)
    if trouve:
        raise RequeteRefusee(
            f"La requete ne se contente pas de lire (« {trouve.group(1).upper()} »)."
        )

    # SELECT ... INTO cree une table.
    if re.search(r"(?<![\w.])into(?![\w.])", code, re.IGNORECASE):
        raise RequeteRefusee("La requete ne se contente pas de lire (« INTO »).")

    # FOR UPDATE / FOR SHARE posent un verrou.
    if re.search(r"(?<![\w.])for\s+(update|share|no\s+key\s+update)(?![\w.])",
                 code, re.IGNORECASE):
        raise RequeteRefusee("La requete poserait un verrou sur les donnees.")

    return corps


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def _dsn_postgresql() -> str:
    manquantes = [
        v for v in ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD")
        if not os.environ.get(v)
    ]
    if manquantes:
        raise RuntimeError("Variables de connexion absentes : " + ", ".join(manquantes))
    return (
        f"host={os.environ['PGHOST']} port={os.environ['PGPORT']} "
        f"dbname={os.environ['PGDATABASE']} user={os.environ['PGUSER']} "
        f"password={os.environ['PGPASSWORD']} connect_timeout=10"
    )


def _executer_postgresql(sql: str) -> Resultat:
    import psycopg

    with psycopg.connect(_dsn_postgresql()) as cnx:
        cnx.read_only = True          # ceinture supplementaire, cote connexion
        with cnx.cursor() as cur:
            cur.execute(sql)
            colonnes = [d.name for d in cur.description]
            lignes = cur.fetchmany(LIMITE_LIGNES + 1)

    tronque = len(lignes) > LIMITE_LIGNES
    return Resultat(
        colonnes=colonnes,
        lignes=[[_texte(v) for v in l] for l in lignes[:LIMITE_LIGNES]],
        sql=sql,
        tronque=tronque,
    )


def _attendre_athena(
    client: Any,
    identifiant: str,
    attendre: Callable[[float], None] = time.sleep,
    essais: int = 60,
    delai: float = 1.0,
) -> None:
    """Attend la fin d'une execution Athena, ou dit pourquoi elle a echoue."""
    for _ in range(essais):
        etat = client.get_query_execution(QueryExecutionId=identifiant)[
            "QueryExecution"
        ]["Status"]
        if etat["State"] == "SUCCEEDED":
            return
        if etat["State"] in ("FAILED", "CANCELLED"):
            raise RuntimeError(
                f"Athena {etat['State']} : "
                f"{etat.get('StateChangeReason', 'sans motif')}"
            )
        attendre(delai)
    raise RuntimeError(f"Athena n'a pas fini en {essais * delai:.0f} s.")


def _executer_athena(sql: str) -> Resultat:
    """Execution sur Athena. Le plafond de lecture est porte par le groupe de
    travail, declare dans Terraform : une requete trop lourde est annulee par
    AWS, pas par ce code."""
    import boto3

    base = os.environ.get("ATHENA_BASE")
    groupe = os.environ.get("ATHENA_GROUPE_TRAVAIL")
    if not base or not groupe:
        raise RuntimeError("ATHENA_BASE et ATHENA_GROUPE_TRAVAIL sont obligatoires.")

    client = boto3.client("athena")
    demarrage = client.start_query_execution(
        QueryString=sql,
        QueryExecutionContext={"Database": base},
        WorkGroup=groupe,
        # Athena met environ 2,5 s a repondre, quelle que soit la requete :
        # c'est un moteur distribue sur des fichiers, pas une base. Quand la
        # meme requete revient dans l'heure, on sert le resultat deja calcule
        # - quelques centaines de millisecondes, et rien a payer. Les donnees
        # de la saison ne changent pas : le resultat ne peut pas vieillir.
        ResultReuseConfiguration={
            "ResultReuseByAgeConfiguration": {
                "Enabled": True,
                "MaxAgeInMinutes": REUTILISATION_MINUTES,
            }
        },
    )
    identifiant = demarrage["QueryExecutionId"]

    # L'attente se fait a la main : boto3 n'expose aucun « waiter » pour
    # Athena.
    #
    # Constate le 25/12/2026 : ce code appelait get_waiter("query_succeeded"),
    # protege par un hasattr(client, "get_waiter") — garde illusoire, car la
    # methode existe toujours ; c'est le nom du waiter qui n'existe pas. Toute
    # requete echouait donc sur « Waiter does not exist: query_succeeded », et
    # l'agent repondait qu'il n'obtenait aucune ligne.
    #
    # Le motif d'echec d'Athena est remonte tel quel : une requete refusee doit
    # dire pourquoi, sans quoi le modele ne peut pas corriger son SQL.
    _attendre_athena(client, identifiant)

    pages = client.get_paginator("get_query_results").paginate(
        QueryExecutionId=identifiant,
        PaginationConfig={"MaxItems": LIMITE_LIGNES + 1},
    )
    colonnes: list[str] = []
    lignes: list[list[str]] = []
    for page in pages:
        if not colonnes:
            colonnes = [
                c["Name"]
                for c in page["ResultSet"]["ResultSetMetadata"]["ColumnInfo"]
            ]
            donnees = page["ResultSet"]["Rows"][1:]   # la premiere ligne est l'en-tete
        else:
            donnees = page["ResultSet"]["Rows"]
        for ligne in donnees:
            lignes.append([c.get("VarCharValue", "") for c in ligne["Data"]])

    return Resultat(
        colonnes=colonnes,
        lignes=lignes[:LIMITE_LIGNES],
        sql=sql,
        tronque=len(lignes) > LIMITE_LIGNES,
    )


MOTEURS = {"postgresql": _executer_postgresql, "athena": _executer_athena}


def _texte(valeur: object) -> str:
    import datetime
    import decimal

    if valeur is None:
        return ""
    if isinstance(valeur, decimal.Decimal):
        return str(int(valeur)) if valeur == valeur.to_integral_value() else str(valeur)
    if isinstance(valeur, float) and valeur.is_integer():
        return str(int(valeur))
    if isinstance(valeur, datetime.date):
        return valeur.isoformat()
    if isinstance(valeur, bool):
        return "oui" if valeur else "non"
    return str(valeur)


def executer(sql: str) -> Resultat:
    """Verifie puis execute. Leve RequeteRefusee si ce n'est pas une lecture."""
    propre = verifier(sql)
    moteur = os.environ.get("MOTEUR", "postgresql").lower()
    if moteur not in MOTEURS:
        raise RuntimeError(
            f"MOTEUR inconnu : {moteur!r}. Valeurs possibles : {', '.join(MOTEURS)}."
        )
    return MOTEURS[moteur](propre)
