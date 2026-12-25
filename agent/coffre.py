"""Lecture des secrets dans SSM Parameter Store, au demarrage du serveur.

En local, SSM_PREFIXE n'est pas defini : rien n'est lu, les variables
d'environnement habituelles servent (DEEPSEEK_API_KEY, etc.). Dans le
conteneur AgentCore, SSM_PREFIXE=/foot-espagne : la cle LLM et le nom du
modele viennent de SSM, et la cle n'apparait donc ni dans le depot, ni dans
l'etat Terraform, ni dans l'environnement de la fonction.

Noms neutres, pour qu'une cle de n'importe quel fournisseur LLM convienne :
  <prefixe>/cle-api     SecureString, la cle
  <prefixe>/modele-api  String, le modele LiteLLM (ex. deepseek/deepseek-flash)

Le parametre de la cle n'est pas cree par Terraform : il se depose a la main
et s'efface a la suppression de l'application (infra/ci.sh supprimer).
"""

from __future__ import annotations

import logging
import os
from collections.abc import MutableMapping
from typing import Any

# suffixe -> faut-il dechiffrer ?
NOMS: dict[str, bool] = {
    "cle-api": True,
    "modele-api": False,
}


def lire_ssm(prefixe: str, client: Any = None) -> dict[str, str]:
    """Lit <prefixe>/cle-api et <prefixe>/modele-api ; ne journalise aucune valeur."""
    prefixe = prefixe.strip().rstrip("/")
    if not prefixe:
        return {}
    if client is None:
        import boto3

        client = boto3.client("ssm")
    valeurs: dict[str, str] = {}
    for suffixe, dechiffrer in NOMS.items():
        reponse = client.get_parameter(
            Name=f"{prefixe}/{suffixe}", WithDecryption=dechiffrer
        )
        valeurs[suffixe] = reponse["Parameter"]["Value"]
    return valeurs


def appliquer(
    valeurs: dict[str, str], environ: MutableMapping[str, str] | None = None
) -> None:
    """Reporte les valeurs dans l'environnement, sous des noms generiques.

    CLE_API_LLM est passee explicitement a LiteLlm par agent.agent : peu
    importe le nom que LiteLLM attendrait dans l'environnement pour le
    fournisseur choisi. DEEPSEEK_API_KEY reste aussi renseignee pour le
    fournisseur DeepSeek, au cas ou LiteLLM le resoudrait seul.
    """
    cible = os.environ if environ is None else environ
    cle = valeurs.get("cle-api", "").strip()
    modele = valeurs.get("modele-api", "").strip()
    if not cle or not modele:
        raise RuntimeError("SSM : cle-api et modele-api doivent etre non vides.")
    cible["CLE_API_LLM"] = cle
    cible["MODELE_API"] = modele
    if modele.lower().startswith("deepseek/"):
        cible["DEEPSEEK_API_KEY"] = cle


def charger_coffre(environ: MutableMapping[str, str] | None = None) -> dict[str, str]:
    """Charge les secrets si SSM_PREFIXE est defini ; sinon ne fait rien."""
    cible = os.environ if environ is None else environ
    prefixe = cible.get("SSM_PREFIXE", "").strip()
    if not prefixe:
        return {}
    valeurs = lire_ssm(prefixe)
    appliquer(valeurs, cible)
    # Jamais la valeur, seulement le prefixe.
    logging.getLogger(__name__).info("SSM : cle et modele lus sous %s", prefixe)
    return valeurs
