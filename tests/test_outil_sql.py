"""Tests de l'outil SQL. Aucune base, aucun reseau : seule la verification.

L'ecart E4 du brief demande que l'agent ne puisse pas modifier les donnees.
Sur AWS c'est le role qui l'interdit ; ici on verifie la ceinture, celle qui
permet d'expliquer le refus a l'utilisateur au lieu de lui montrer une erreur.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.outil_sql import (  # noqa: E402
    RequeteRefusee,
    _attendre_athena,
    verifier,
)


# ---------------------------------------------------------------------------
# Ce qui doit passer
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "SELECT 1",
    "select joueur from buts",
    "SELECT joueur, count(*) FROM buts GROUP BY joueur ORDER BY 2 DESC LIMIT 3",
    "WITH c AS (SELECT 1 AS n) SELECT n FROM c",
    "SELECT * FROM matchs WHERE club_domicile = 'Barcelona';",      # point-virgule final
    "  \n SELECT 1 \n ",                                            # espaces autour
    "(SELECT 1)",
    "SELECT * FROM matchs ORDER BY date DESC LIMIT 10",
])
def test_une_lecture_est_acceptee(sql):
    assert verifier(sql)


def test_un_nom_de_club_contenant_un_mot_interdit_reste_accepte():
    # Le mot « update » est ici dans une chaine, pas dans le code.
    assert verifier("SELECT * FROM matchs WHERE stade = 'Stade Update, Ville'")


def test_une_colonne_nommee_set_reste_acceptee():
    assert verifier('SELECT "set" FROM matchs')


# ---------------------------------------------------------------------------
# Ce qui doit etre refuse
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "INSERT INTO matchs VALUES (1)",
    "UPDATE matchs SET journee = 2",
    "DELETE FROM matchs",
    "DROP TABLE matchs",
    "CREATE TABLE zz (i int)",
    "ALTER TABLE matchs ADD COLUMN x int",
    "TRUNCATE matchs",
    "GRANT SELECT ON matchs TO public",
    "UNLOAD (SELECT 1) TO 's3://x/'",
    "COPY matchs TO '/tmp/x.csv'",
    "VACUUM",
])
def test_une_ecriture_est_refusee(sql):
    with pytest.raises(RequeteRefusee):
        verifier(sql)


def test_deux_requetes_a_la_suite_sont_refusees():
    with pytest.raises(RequeteRefusee, match="une seule requete"):
        verifier("SELECT 1; DROP TABLE matchs")


def test_deux_lectures_a_la_suite_sont_aussi_refusees():
    with pytest.raises(RequeteRefusee, match="une seule requete"):
        verifier("SELECT 1; SELECT 2")


def test_un_commentaire_ne_masque_pas_une_ecriture():
    with pytest.raises(RequeteRefusee):
        verifier("/* SELECT */ DROP TABLE matchs")
    with pytest.raises(RequeteRefusee):
        verifier("-- lecture\nDROP TABLE matchs")


def test_une_ecriture_cachee_derriere_un_commentaire_de_bloc_est_vue():
    with pytest.raises(RequeteRefusee):
        verifier("SELECT 1 /* ruse */ ; DELETE FROM matchs")


def test_select_into_est_refuse():
    with pytest.raises(RequeteRefusee, match="INTO"):
        verifier("SELECT * INTO copie FROM matchs")


def test_un_verrou_est_refuse():
    # FOR UPDATE tombe deja sur le mot « update ». FOR SHARE, lui, n'est
    # attrape que par le controle des verrous : c'est donc le cas utile.
    with pytest.raises(RequeteRefusee):
        verifier("SELECT * FROM matchs FOR UPDATE")
    with pytest.raises(RequeteRefusee, match="verrou"):
        verifier("SELECT * FROM matchs FOR SHARE")


def test_la_casse_ne_change_rien():
    with pytest.raises(RequeteRefusee):
        verifier("DrOp TaBlE matchs")


def test_une_requete_vide_est_refusee():
    with pytest.raises(RequeteRefusee, match="vide"):
        verifier("   ")


def test_une_requete_qui_ne_commence_pas_par_une_lecture_est_refusee():
    with pytest.raises(RequeteRefusee, match="SELECT"):
        verifier("EXPLAIN ANALYZE SELECT 1")


# ---------------------------------------------------------------------------
# L'attente d'Athena
# ---------------------------------------------------------------------------

class _FauxAthena:
    """Un client Athena qui ne connait que get_query_execution.

    Il n'expose volontairement aucun waiter : boto3 n'en a pas pour Athena,
    et un double qui en fournirait un validerait un code faux.
    """

    def __init__(self, etats):
        self.etats = list(etats)
        self.appels = 0

    def get_query_execution(self, QueryExecutionId):  # noqa: N803, ARG002
        etat = self.etats[min(self.appels, len(self.etats) - 1)]
        self.appels += 1
        return {"QueryExecution": {"Status": etat}}


def test_l_attente_athena_se_fait_sans_waiter():
    """Cas vecu le 25/12/2026 : « Waiter does not exist: query_succeeded ».

    Le code appelait get_waiter("query_succeeded"), protege par un
    hasattr(client, "get_waiter") — garde illusoire, car la methode existe
    toujours : c'est le nom du waiter qui n'existe pas. Toute requete
    echouait, et l'agent repondait qu'il n'obtenait aucune ligne.
    """
    client = _FauxAthena([{"State": "QUEUED"}, {"State": "RUNNING"}, {"State": "SUCCEEDED"}])
    pauses = []

    _attendre_athena(client, "id-1", attendre=pauses.append, delai=0.5)

    assert client.appels == 3
    assert pauses == [0.5, 0.5]


def test_un_echec_athena_remonte_son_motif():
    """Une requete refusee doit dire pourquoi : sans le motif, le modele ne
    peut pas corriger son SQL."""
    client = _FauxAthena([
        {"State": "FAILED", "StateChangeReason": "COLUMN_NOT_FOUND: joueurr"}
    ])

    with pytest.raises(RuntimeError, match="COLUMN_NOT_FOUND"):
        _attendre_athena(client, "id-2", attendre=lambda _: None)


def test_une_attente_sans_fin_est_interrompue():
    client = _FauxAthena([{"State": "RUNNING"}])

    with pytest.raises(RuntimeError, match="n'a pas fini"):
        _attendre_athena(client, "id-3", attendre=lambda _: None, essais=3, delai=1.0)


def test_athena_resert_un_resultat_deja_calcule(monkeypatch):
    """Athena coute 2,5 s par requete : la meme question doit pouvoir
    resservir un resultat recent plutot que de tout recalculer."""
    import agent.outil_sql as outil

    appels = {}

    class _Client:
        def start_query_execution(self, **params):
            appels.update(params)
            return {"QueryExecutionId": "id-1"}

        def get_query_execution(self, **_):
            return {"QueryExecution": {"Status": {"State": "SUCCEEDED"}}}

        def get_paginator(self, _nom):
            resultats = {
                "ResultSet": {
                    "ResultSetMetadata": {"ColumnInfo": [{"Name": "n", "Type": "bigint"}]},
                    "Rows": [
                        {"Data": [{"VarCharValue": "n"}]},
                        {"Data": [{"VarCharValue": "380"}]},
                    ],
                }
            }
            return type("P", (), {"paginate": staticmethod(lambda **_k: iter([resultats]))})()

    monkeypatch.setenv("ATHENA_BASE", "foot_espagne_agent")
    monkeypatch.setenv("ATHENA_GROUPE_TRAVAIL", "foot-espagne-agent")
    # boto3 est importe dans la fonction : on remplace le module lui-meme.
    faux_boto3 = types.ModuleType("boto3")
    faux_boto3.client = lambda *_a, **_k: _Client()  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "boto3", faux_boto3)

    outil._executer_athena("SELECT count(*) AS n FROM matchs")

    reutilisation = appels["ResultReuseConfiguration"]["ResultReuseByAgeConfiguration"]
    assert reutilisation["Enabled"] is True
    assert reutilisation["MaxAgeInMinutes"] == outil.REUTILISATION_MINUTES
