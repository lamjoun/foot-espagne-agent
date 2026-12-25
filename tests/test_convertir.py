"""Tests du decoupage du fichier source.

    pytest

Ils ne demandent ni base, ni reseau, ni modele. Chaque test vise un piege
reel du fichier, repere a la lecture de la source ; voir docs/BRIEF-DEVELOPPEUR.md,
section 2, « Pieges du fichier ».
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from donnees.convertir import (  # noqa: E402
    ErreurDecoupage,
    _evenements,
    _segments,
    appliquer_expulsions,
    controler,
    decouper,
    ecrire,
    rassembler,
)

EN_TETE = "= Spain | Primera Division 2025/26\n# Dates Fri Aug 15 2025 - Sun May 24 2026\n"
JOURNEE = "\u25aa Regular Season - 1\n"


def construire(bloc: str) -> str:
    return EN_TETE + "\n" + JOURNEE + bloc


# ---------------------------------------------------------------------------
# Decoupage respectant les parentheses
# ---------------------------------------------------------------------------

def test_segments_ignore_les_separateurs_entre_parentheses():
    texte = "Pablo Ibanez (79' Carlos BENAVIDEZ (89' Denis SUAREZ)), Autre Joueur"
    assert _segments(texte, (",",)) == [
        "Pablo Ibanez (79' Carlos BENAVIDEZ (89' Denis SUAREZ))",
        "Autre Joueur",
    ]


def test_segments_coupe_sur_le_tiret_de_position():
    assert _segments("Gardien - Defenseur, Autre", (",", " - ")) == [
        "Gardien", "Defenseur", "Autre",
    ]


def test_segments_refuse_une_parenthese_non_refermee():
    with pytest.raises(ErreurDecoupage):
        _segments("Nom (79' Autre", (",",))


# ---------------------------------------------------------------------------
# Lecture des minutes
# ---------------------------------------------------------------------------

def test_un_joueur_qui_marque_deux_fois_n_est_nomme_qu_une_fois():
    assert _evenements("Nom 12', 45'(p)") == [
        ("Nom", 12, None),
        ("Nom", 45, "(p)"),
    ]


def test_le_temps_additionnel_est_ramene_a_la_minute_reglementaire():
    assert _evenements("Lamine YAMAL 90+4'") == [("Lamine YAMAL", 90, None)]


def test_le_marqueur_de_capitaine_est_retire():
    assert _evenements("Antonio Raillo [c] 23'") == [("Antonio Raillo", 23, None)]


def test_un_evenement_sans_minute_est_une_erreur():
    with pytest.raises(ErreurDecoupage):
        _evenements("Nom sans minute")


# ---------------------------------------------------------------------------
# Buts
# ---------------------------------------------------------------------------

BLOC_OG = """Sat Aug 23 21:30 UTC+2 @ Estadio Ciudad de Valencia, Valencia, Att: 23415
  Levante UD v Barcelona  2-3 (2-0)
     (Ivan Romero 15', Jose Luis Morales 45+7'(p);
      PEDRI 49', Ferran TORRES 52', Unai Elgezabal 90+1'(og))

Levante UD: A - B, C, D, E, F, G, H, I, J, K
Barcelona: L - M, N, O, P, Q, R, S, T, U, V
"""


def test_le_but_contre_son_camp_va_au_club_qui_en_profite():
    matchs = decouper(construire(BLOC_OG))
    buts = matchs[0].buts
    og = [b for b in buts if b["type"] == "contre son camp"]
    assert len(og) == 1
    # Elgezabal joue a Levante, mais son but profite a Barcelone.
    assert og[0]["joueur"] == "Unai Elgezabal"
    assert og[0]["club"] == "Barcelona"
    assert og[0]["minute"] == 90


def test_le_point_virgule_separe_les_deux_clubs():
    matchs = decouper(construire(BLOC_OG))
    par_club = {}
    for b in matchs[0].buts:
        par_club[b["club"]] = par_club.get(b["club"], 0) + 1
    assert par_club == {"Levante UD": 2, "Barcelona": 3}


def test_les_types_de_buts_sont_reconnus():
    matchs = decouper(construire(BLOC_OG))
    types = sorted(b["type"] for b in matchs[0].buts)
    assert types == ["contre son camp", "jeu", "jeu", "jeu", "penalty"]


BLOC_UN_SEUL_MARQUEUR = """Sat Aug 16 19:30 UTC+2 @ Un Stade, Une Ville, Att: 100
  Club A v Club B  0-2 (0-1)
     (Buteur Un 10', Buteur Deux 70')

Club A: A - B, C, D, E, F, G, H, I, J, K
Club B: L - M, N, O, P, Q, R, S, T, U, V
"""


def test_sans_point_virgule_le_score_dit_qui_a_marque():
    matchs = decouper(construire(BLOC_UN_SEUL_MARQUEUR))
    assert {b["club"] for b in matchs[0].buts} == {"Club B"}


BLOC_ZERO_ZERO = """Sat Aug 16 19:30 UTC+2 @ Un Stade, Une Ville, Att: 100
  Club A v Club B  0-0 (0-0)

Club A: A - B, C, D, E, F, G, H, I, J, K
Club B: L - M, N, O, P, Q, R, S, T, U, V
"""


def test_un_match_nul_et_vierge_n_a_aucun_but():
    matchs = decouper(construire(BLOC_ZERO_ZERO))
    assert matchs[0].buts == []
    assert len(matchs[0].participations) == 22


# ---------------------------------------------------------------------------
# Compositions
# ---------------------------------------------------------------------------

BLOC_REMPLACEMENT_EN_CHAINE = """Sat Aug 16 19:30 UTC+2 @ Un Stade, Une Ville, Att: 100
  Club A v Club B  0-0 (0-0)

Club A: Pablo Ibanez (79' Carlos BENAVIDEZ (89' Denis SUAREZ)) - B, C, D, E,
      F, G, H, I, J, K
Club B: L - M, N, O, P, Q, R, S, T, U, V
"""


def test_un_remplacant_lui_meme_remplace_donne_trois_lignes():
    matchs = decouper(construire(BLOC_REMPLACEMENT_EN_CHAINE))
    chaine = [
        p for p in matchs[0].participations
        if p["joueur"] in ("Pablo Ibanez", "Carlos BENAVIDEZ", "Denis SUAREZ")
    ]
    assert [(p["joueur"], p["titulaire"], p["minute_entree"], p["minute_sortie"])
            for p in chaine] == [
        ("Pablo Ibanez", 1, 0, 79),
        ("Carlos BENAVIDEZ", 0, 79, 89),
        ("Denis SUAREZ", 0, 89, None),
    ]


def test_une_composition_coupee_sur_plusieurs_lignes_garde_onze_titulaires():
    matchs = decouper(construire(BLOC_REMPLACEMENT_EN_CHAINE))
    titulaires = [
        p for p in matchs[0].participations
        if p["titulaire"] and p["club"] == "Club A"
    ]
    assert len(titulaires) == 11


# ---------------------------------------------------------------------------
# Cartons
# ---------------------------------------------------------------------------

BLOC_CARTONS = """Sat Aug 16 19:30 UTC+2 @ Un Stade, Une Ville, Att: 100
  Club A v Club B  0-0 (0-0)

Club A: A - B, C, D, E, F, G, H, I, J, K
    Yellow: B 9', C 24',
      D 42'
    Yellow-Red: C 33'
    Red:    A 39'
Club B: L - M, N, O, P, Q, R, S, T, U, V
"""


def test_les_couleurs_sont_traduites():
    matchs = decouper(construire(BLOC_CARTONS))
    obtenus = sorted((c["joueur"], c["couleur"], c["minute"]) for c in matchs[0].cartons)
    assert obtenus == [
        ("A", "rouge", 39),
        ("B", "jaune", 9),
        ("C", "jaune", 24),
        ("C", "second jaune", 33),
        ("D", "jaune", 42),
    ]


def test_une_liste_de_cartons_continue_sur_la_ligne_suivante():
    matchs = decouper(construire(BLOC_CARTONS))
    assert any(c["joueur"] == "D" for c in matchs[0].cartons)


def test_les_cartons_vont_au_club_de_la_composition_qui_precede():
    matchs = decouper(construire(BLOC_CARTONS))
    assert {c["club"] for c in matchs[0].cartons} == {"Club A"}


def test_un_joueur_expulse_sort_a_la_minute_du_carton():
    matchs = decouper(construire(BLOC_CARTONS))
    appliquer_expulsions(matchs)
    sorties = {
        p["joueur"]: p["minute_sortie"]
        for p in matchs[0].participations if p["club"] == "Club A"
    }
    assert sorties["A"] == 39      # carton rouge a la 39e
    assert sorties["C"] == 33      # second jaune a la 33e
    assert sorties["B"] is None    # un simple avertissement ne fait pas sortir


# ---------------------------------------------------------------------------
# En-tete du match
# ---------------------------------------------------------------------------

def test_le_stade_garde_sa_virgule_et_l_affluence_est_un_nombre():
    matchs = decouper(construire(BLOC_OG))
    assert matchs[0].stade == "Estadio Ciudad de Valencia, Valencia"
    assert matchs[0].affluence == 23415


def test_l_annee_se_deduit_du_mois():
    aout = decouper(construire(BLOC_OG))[0]
    assert aout.date.startswith("2025-08")

    bloc_mai = BLOC_OG.replace("Sat Aug 23", "Sun May 24").replace("Aug", "May")
    mai = decouper(construire(bloc_mai))[0]
    assert mai.date.startswith("2026-05")


def test_la_journee_est_reprise_du_marqueur():
    assert decouper(construire(BLOC_OG))[0].journee == 1


def test_un_match_sans_journee_est_une_erreur():
    with pytest.raises(ErreurDecoupage):
        decouper(EN_TETE + "\n" + BLOC_ZERO_ZERO)


# ---------------------------------------------------------------------------
# Resultats par club et controles
# ---------------------------------------------------------------------------

def test_les_points_suivent_victoire_nul_defaite():
    matchs = decouper(construire(BLOC_OG))          # Levante 2 - 3 Barcelona
    lignes = rassembler(matchs)["resultats_clubs"]
    points = {l["club"]: l["points"] for l in lignes}
    assert points == {"Levante UD": 0, "Barcelona": 3}

    nul = decouper(construire(BLOC_ZERO_ZERO))
    points_nul = {l["club"]: l["points"] for l in rassembler(nul)["resultats_clubs"]}
    assert points_nul == {"Club A": 1, "Club B": 1}


def test_les_buts_encaisses_comprennent_les_buts_contre_son_camp():
    matchs = decouper(construire(BLOC_OG))
    lignes = rassembler(matchs)["resultats_clubs"]
    encaisses = {l["club"]: l["buts_encaisses"] for l in lignes}
    # Levante encaisse 3 buts, dont celui inscrit par son propre joueur.
    assert encaisses["Levante UD"] == 3


def test_le_controle_detecte_un_score_qui_ne_colle_pas_aux_buteurs():
    bloc_faux = BLOC_OG.replace("2-3 (2-0)", "2-4 (2-0)")
    tables = rassembler(decouper(construire(bloc_faux)))
    anomalies = controler(tables)
    assert any("buts pour un score" in a for a in anomalies)


def test_le_controle_detecte_une_composition_incomplete():
    bloc_faux = BLOC_ZERO_ZERO.replace("Club A: A - B, C, D, E, F, G, H, I, J, K",
                                       "Club A: A - B, C, D")
    tables = rassembler(decouper(construire(bloc_faux)))
    anomalies = controler(tables)
    assert any("titulaires" in a for a in anomalies)


def test_le_controle_refuse_un_separateur_dans_une_valeur():
    bloc_faux = BLOC_ZERO_ZERO.replace("Un Stade, Une Ville", "Un Stade; Une Ville")
    tables = rassembler(decouper(construire(bloc_faux)))
    anomalies = controler(tables)
    assert any("separateur" in a.lower() or ";" in a for a in anomalies)


def test_les_booleens_partent_en_true_false_dans_le_csv(tmp_path: Path) -> None:
    # LazySimpleSerDe (Athena) lit true/false ; 1/0 ne serait lu que vide.
    tables = {
        "resultats_clubs": [
            {"match_id": 1, "club": "A", "adversaire": "B", "a_domicile": 1,
             "buts_marques": 2, "buts_encaisses": 0, "points": 3},
            {"match_id": 1, "club": "B", "adversaire": "A", "a_domicile": 0,
             "buts_marques": 0, "buts_encaisses": 2, "points": 0},
        ],
        "participations": [
            {"match_id": 1, "joueur": "X", "club": "A", "titulaire": 1,
             "minute_entree": 0, "minute_sortie": 90},
            {"match_id": 1, "joueur": "Y", "club": "A", "titulaire": 0,
             "minute_entree": 70, "minute_sortie": None},
        ],
    }
    ecrire(tables, tmp_path)
    resultats = (tmp_path / "resultats_clubs.csv").read_text(encoding="utf-8").splitlines()
    assert resultats[1:] == [
        "1;A;B;true;2;0;3",
        "1;B;A;false;0;2;0",
    ]
    participations = (tmp_path / "participations.csv").read_text(encoding="utf-8").splitlines()
    assert participations[1:] == [
        "1;X;A;true;0;90",
        "1;Y;A;false;70;",
    ]
