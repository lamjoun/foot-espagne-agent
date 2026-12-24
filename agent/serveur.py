"""Le serveur de l'agent : le meme en local et dans le conteneur AgentCore.

    python agent/serveur.py                en local, sur 127.0.0.1:8080
    AGENT_HOTE=0.0.0.0 python agent/serveur.py    dans le conteneur

AgentCore impose trois choses, respectees ici :
  - le port 8080 ;
  - un chemin /invocations qui recoit les questions ;
  - un chemin /ping qui dit si le service est vivant.

La page parle a l'agent par le protocole AG-UI, que CopilotKit sait emettre
et qu'AgentCore sait transporter. C'est pourquoi /invocations est servi par
ag-ui-adk plutot que par du code maison.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ag_ui_adk import ADKAgent, add_adk_fastapi_endpoint
from fastapi import FastAPI

from agent.agent import APPLICATION, construire_agent

logging.basicConfig(
    level=os.environ.get("JOURNAL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

# Hypothese Q6 du brief : une discussion inactive est oubliee. Le delai de
# 20 minutes est celui d'AgentCore ; la page previent l'utilisateur quand la
# discussion repart de zero.
INACTIVITE = int(os.environ.get("DISCUSSION_INACTIVITE", "1200"))

# Les modeles proposes, sous la forme « cle=modele », separes par des
# virgules. Chacun recoit son propre chemin : /invocations/api,
# /invocations/bedrock. La page choisit un chemin, jamais un nom de modele :
# un visiteur ne peut donc pas reclamer un modele que nous n'avons pas
# declare ici, ni faire grimper la facture en demandant le plus gros.
MODELES = os.environ.get(
    "MODELES",
    "api=deepseek/deepseek-flash,bedrock=bedrock/eu.anthropic.claude-haiku-5-5",
)


def lire_modeles(valeur: str) -> dict[str, str]:
    """Lit « cle=modele,cle=modele » en refusant les entrees mal formees."""
    choix: dict[str, str] = {}
    for morceau in valeur.split(","):
        morceau = morceau.strip()
        if not morceau:
            continue
        if "=" not in morceau:
            raise ValueError(
                f"MODELES : « {morceau} » n'est pas de la forme cle=modele."
            )
        cle, modele = (part.strip() for part in morceau.split("=", 1))
        if not cle.isidentifier() or not modele:
            raise ValueError(f"MODELES : « {morceau} » est inutilisable.")
        choix[cle] = modele
    if not choix:
        raise ValueError("MODELES : aucun modele declare.")
    return choix


application = FastAPI(
    title="foot-espagne-agent",
    description="Agent de questions sur le championnat d'Espagne 2025-26.",
)


def _monter(modele: str | None, chemin: str) -> None:
    add_adk_fastapi_endpoint(
        application,
        ADKAgent(
            adk_agent=construire_agent(modele),
            app_name=APPLICATION,
            user_id="utilisateur",
            session_timeout_seconds=INACTIVITE,
            # La page tient un fil de discussion ; on s'en sert comme
            # identifiant de session, pour que la memoire suive le fil et
            # rien d'autre.
            use_thread_id_as_session_id=True,
        ),
        path=chemin,
    )


CHOIX = lire_modeles(MODELES)
for _cle, _modele in CHOIX.items():
    _monter(_modele, f"/invocations/{_cle}")

# Le chemin nu reste servi : c'est celui qu'AgentCore appelle, et il suit la
# variable MODELE comme avant.
_monter(None, "/invocations")


@application.get("/modeles")
def modeles() -> dict[str, str]:
    """Les modeles proposes, pour que la page sache quoi afficher."""
    return CHOIX


@application.get("/ping")
def ping() -> dict[str, str]:
    """Sonde de vie, exigee par AgentCore."""
    return {"status": "Healthy"}


def main() -> None:
    import uvicorn

    uvicorn.run(
        application,
        host=os.environ.get("AGENT_HOTE", "127.0.0.1"),
        port=int(os.environ.get("AGENT_PORT", "8080")),
        log_level=os.environ.get("JOURNAL", "info").lower(),
    )


if __name__ == "__main__":
    main()
