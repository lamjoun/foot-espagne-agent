"""Tests de l'outil SQL. Aucune base, aucun reseau : seule la verification.

L'ecart E4 du brief demande que l'agent ne puisse pas modifier les donnees.
Sur AWS c'est le role qui l'interdit ; ici on verifie la ceinture, celle qui
permet d'expliquer le refus a l'utilisateur au lieu de lui montrer une erreur.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.outil_sql import RequeteRefusee, verifier  # noqa: E402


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
