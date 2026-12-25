"""L'agent : question en francais, reponse en francais, graphique eventuel.

Ce module ne connait ni AWS, ni la page web. Il expose une seule fonction
utile, `repondre`, appelee :
  - par agent/poser.py, en ligne de commande, pour la mise au point ;
  - par le serveur AgentCore, sur /invocations, en production.

Le modele se choisit par la variable MODELE, lue par LiteLLM :
    deepseek/deepseek-flash                 mise au point
    bedrock/eu.anthropic.claude-haiku-5-5   production

Le moteur SQL se choisit par MOTEUR (postgresql ou athena), dans outil_sql.
Changer d'environnement ne demande donc aucune modification de code.
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from dataclasses import dataclass, field

from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from agent.instruction import INSTRUCTION
from agent.outil_sql import RequeteRefusee, executer

APPLICATION = "foot-espagne-agent"
MODELE_DEFAUT = "deepseek/deepseek-flash"

GRAPHIQUES = ("barres", "courbes", "camembert", "aucun")
RE_GRAPHIQUE = re.compile(r"^\s*GRAPHIQUE\s*:\s*(\w+)\s*$", re.IGNORECASE | re.MULTILINE)

# Le modele pose parfois ses idees avant de rediger. Tout ce qui precede le
# marqueur est son brouillon : l'utilisateur ne doit pas le voir.
RE_MARQUEUR = re.compile(r"R[EÉ]PONSE\s*:", re.IGNORECASE)

MESSAGE_PANNE = (
    "Je n'arrive pas a consulter les donnees pour le moment. "
    "Reessaie dans un instant."
)


@dataclass
class Reponse:
    """Ce que la page affiche : une phrase, un graphique, et la trace SQL."""

    texte: str
    graphique: str | None = None
    requetes: list[str] = field(default_factory=list)
    erreur: bool = False


# ---------------------------------------------------------------------------
# L'outil, vu par le modele
# ---------------------------------------------------------------------------

# Les requetes de la question en cours, pour que la page puisse les montrer
# (ecart E7 du brief : la requete SQL doit etre consultable).
_requetes_en_cours: list[str] = []


def executer_sql(sql: str) -> dict:
    """Execute une requete SQL de lecture sur les donnees du championnat.

    Args:
        sql: la requete, qui doit commencer par SELECT ou WITH.

    Returns:
        Les colonnes et les lignes trouvees, ou la raison du refus.
    """
    _requetes_en_cours.append(" ".join(sql.split()))
    try:
        resultat = executer(sql)
    except RequeteRefusee as refus:
        return {"refuse": str(refus)}
    except Exception as erreur:  # noqa: BLE001
        # Le detail part dans les journaux, pas a l'ecran (ecart E5).
        import logging
        logging.getLogger(__name__).exception("echec de la requete : %s", sql)
        return {"erreur": f"{type(erreur).__name__}", "message": str(erreur)[:300]}

    return {
        "colonnes": resultat.colonnes,
        "lignes": resultat.lignes,
        "tronque": resultat.tronque,
    }


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------

def construire_agent(modele: str | None = None) -> LlmAgent:
    nom_modele = modele or os.environ.get("MODELE", MODELE_DEFAUT)
    # En conteneur, la cle vient de SSM (agent.coffre) sous un nom generique,
    # et on la passe telle quelle a LiteLLM : le fournisseur du modele peut
    # donc changer sans toucher au code. Le chemin Bedrock, lui, s'authentifie
    # par le role AWS du runtime, pas par une cle d'API.
    options: dict[str, str] = {}
    cle = os.environ.get("CLE_API_LLM")
    if cle and not nom_modele.lower().startswith("bedrock/"):
        options["api_key"] = cle
    return LlmAgent(
        name="agent_foot_espagne",
        model=LiteLlm(model=nom_modele, **options),
        instruction=INSTRUCTION,
        tools=[executer_sql],
    )


class Discussion:
    """Une suite de questions qui se souviennent les unes des autres.

    Hypothese Q6 du brief : une discussion perdue repart de zero. Il n'y a
    donc aucune persistance ici, et c'est voulu.
    """

    def __init__(self, identifiant: str | None = None, modele: str | None = None):
        # AgentCore exige un identifiant de session d'au moins 33 caracteres ;
        # un UUID avec ses tirets en fait 36.
        self.identifiant = identifiant or str(uuid.uuid4())
        if len(self.identifiant) < 33:
            raise ValueError(
                "L'identifiant de discussion doit faire au moins 33 caracteres."
            )
        self.utilisateur = "local"
        self._sessions = InMemorySessionService()
        self._runner = Runner(
            app_name=APPLICATION,
            agent=construire_agent(modele),
            session_service=self._sessions,
        )
        self._ouverte = False

    async def _ouvrir(self) -> None:
        if not self._ouverte:
            await self._sessions.create_session(
                app_name=APPLICATION,
                user_id=self.utilisateur,
                session_id=self.identifiant,
            )
            self._ouverte = True

    async def poser_async(self, question: str) -> Reponse:
        await self._ouvrir()
        _requetes_en_cours.clear()

        message = types.Content(role="user", parts=[types.Part(text=question)])
        morceaux: list[str] = []
        try:
            async for evenement in self._runner.run_async(
                user_id=self.utilisateur,
                session_id=self.identifiant,
                new_message=message,
            ):
                if evenement.is_final_response() and evenement.content:
                    for part in evenement.content.parts or []:
                        if part.text:
                            morceaux.append(part.text)
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).exception("echec de l'agent")
            return Reponse(
                texte=MESSAGE_PANNE,
                requetes=list(_requetes_en_cours),
                erreur=True,
            )

        return _mettre_en_forme("".join(morceaux), list(_requetes_en_cours))

    def poser(self, question: str) -> Reponse:
        return asyncio.run(self.poser_async(question))


def _mettre_en_forme(brut: str, requetes: list[str]) -> Reponse:
    """Retire le brouillon eventuel, puis separe la phrase du graphique."""
    marqueurs = list(RE_MARQUEUR.finditer(brut))
    if marqueurs:
        brut = brut[marqueurs[-1].end():]

    graphique: str | None = None
    trouve = RE_GRAPHIQUE.search(brut)
    if trouve:
        valeur = trouve.group(1).lower()
        if valeur in GRAPHIQUES:
            graphique = None if valeur == "aucun" else valeur
        brut = RE_GRAPHIQUE.sub("", brut)

    return Reponse(texte=brut.strip(), graphique=graphique, requetes=requetes)


def repondre(question: str, discussion: Discussion | None = None) -> Reponse:
    """Repond a une question isolee. Pour un enchainement, garder la Discussion."""
    return (discussion or Discussion()).poser(question)
