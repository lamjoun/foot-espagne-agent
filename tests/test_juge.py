"""Tests du juge des 12 questions, sans modele ni AWS.

Le juge decide si une reponse est juste. S'il se trompe, il accuse le
produit a tort — ou pire, il laisse passer une faute. Les deux cas se sont
presentes le 25/12/2026, lors du premier passage contre Athena : deux
reponses exactes ont ete declarees fausses.

Ces tests portent donc sur le juge, pas sur l'agent.
"""

from __future__ import annotations

from tests.jouer_questions import nombres


def test_une_annee_suivie_d_un_nombre_reste_deux_nombres() -> None:
    """« la saison 2025-26, 896 buts » : 26 et 896, jamais 26896.

    Le motif acceptait n'importe quelle suite de separateurs. La virgule
    suivie d'une espace — ponctuation francaise ordinaire — etait donc lue
    comme un separateur de milliers, et la reponse exacte de l'agent
    paraissait fausse.
    """
    lus = nombres("Sur les 1024 buts de la saison 2025-26, 896 dans le jeu")
    assert 896 in lus
    assert 1024 in lus
    assert 26896 not in lus


def test_les_vrais_separateurs_de_milliers_restent_compris() -> None:
    """Une affluence s'ecrit « 71 549 » ou « 71.549 » : c'est un seul nombre."""
    for ecriture in ("71 549", "71.549", "71,549", "71\u00a0549"):
        assert nombres(f"affluence de {ecriture} spectateurs") == [71549], ecriture


def test_un_score_donne_deux_nombres() -> None:
    assert nombres("victoire 6-0 au Camp Nou") == [6, 0]
