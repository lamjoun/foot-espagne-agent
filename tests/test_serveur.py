"""Tests de l'aiguillage par en-tete et de la lecture des secrets SSM.

Aucun reseau, aucun compte AWS : le client SSM est remplace par un double.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent import coffre  # noqa: E402
from agent.serveur import ENTETE_MODELE, chemin_aiguille  # noqa: E402


# ---------------------------------------------------------------------------
# Aiguillage du modele par en-tete (chemin AgentCore)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("chemin", "entetes", "attendu"),
    [
        ("/invocations", {ENTETE_MODELE: "api"}, "/invocations/api"),
        ("/invocations", {ENTETE_MODELE: "bedrock"}, "/invocations/bedrock"),
        ("/invocations/", {ENTETE_MODELE: " API "}, "/invocations/api"),
        # Un en-tete inconnu ne doit jamais ouvrir un modele non declare.
        ("/invocations", {ENTETE_MODELE: "gros-modele"}, "/invocations"),
        ("/invocations", {}, "/invocations"),
        # Les chemins locaux explicites ne sont pas touches.
        ("/invocations/api", {ENTETE_MODELE: "bedrock"}, "/invocations/api"),
        ("/ping", {ENTETE_MODELE: "api"}, "/ping"),
        ("/modeles", {}, "/modeles"),
    ],
)
def test_aiguillage(chemin, entetes, attendu):
    assert chemin_aiguille(chemin, entetes) == attendu


# ---------------------------------------------------------------------------
# Secrets SSM
# ---------------------------------------------------------------------------

class FauxSsm:
    """Un client SSM minimal ; retient seulement les noms demandes."""

    def __init__(self, valeurs: dict[str, str]):
        self.valeurs = valeurs
        self.appels: list[tuple[str, bool]] = []

    def get_parameter(self, Name: str, WithDecryption: bool = False) -> dict:
        self.appels.append((Name, WithDecryption))
        return {"Parameter": {"Name": Name, "Value": self.valeurs.get(Name, "")}}


def test_lire_ssm_dechiffre_la_cle_et_lit_le_modele():
    client = FauxSsm(
        {
            "/foot-espagne/cle-api": "sk-test",
            "/foot-espagne/modele-api": "deepseek/deepseek-flash",
        }
    )
    valeurs = coffre.lire_ssm("/foot-espagne/", client)
    assert valeurs == {"cle-api": "sk-test", "modele-api": "deepseek/deepseek-flash"}
    assert ("/foot-espagne/cle-api", True) in client.appels
    assert ("/foot-espagne/modele-api", False) in client.appels


def test_appliquer_range_la_cle_sous_un_nom_generique():
    environ: dict[str, str] = {}
    coffre.appliquer({"cle-api": "sk-test", "modele-api": "deepseek/deepseek-flash"}, environ)
    assert environ == {
        "CLE_API_LLM": "sk-test",
        "MODELE_API": "deepseek/deepseek-flash",
        "DEEPSEEK_API_KEY": "sk-test",
    }


def test_appliquer_accepte_un_autre_fournisseur_sans_fixer_sa_variable():
    environ: dict[str, str] = {}
    coffre.appliquer({"cle-api": "sk-autre", "modele-api": "openai/gpt-x"}, environ)
    assert environ["CLE_API_LLM"] == "sk-autre"
    assert "DEEPSEEK_API_KEY" not in environ


@pytest.mark.parametrize("valeurs", [{"cle-api": "x", "modele-api": " "}, {"cle-api": "", "modele-api": "m"}])
def test_appliquer_refuse_une_valeur_vide(valeurs):
    with pytest.raises(RuntimeError):
        coffre.appliquer(valeurs, {})


def test_sans_prefixe_rien_n_est_lu(monkeypatch):
    monkeypatch.delenv("SSM_PREFIXE", raising=False)
    assert coffre.charger_coffre({}) == {}
