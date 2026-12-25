"use client";

/**
 * L'enveloppe CopilotKit. Elle pointe vers la route interne, qui relaie vers
 * l'agent : la page ne connaît jamais l'adresse de l'agent elle-même.
 *
 * C'est aussi ici que se choisit le modèle. La page ne nomme pas un modèle,
 * elle désigne un agent déclaré côté serveur — la liste est donc fermée.
 * Changer de modèle change de fil de discussion, d'où la clé de remontage :
 * mélanger dans un même fil les réponses de deux modèles rendrait toute
 * comparaison douteuse.
 *
 * « Recommencer » remonte l'ensemble de la même façon : le fil repart vide,
 * et le compteur de questions, lui, reste tenu par le serveur.
 */

import { CopilotKit } from "@copilotkit/react-core";
import { useState } from "react";

import { Connexion } from "@/components/Connexion";
import { Discussion } from "@/components/Discussion";

export type Moteur = "api" | "bedrock";

export default function Accueil() {
  return <Connexion enfants={(jeton) => <Fil jeton={jeton} />} />;
}

function Fil({ jeton }: { jeton: string | null }) {
  const [moteur, setMoteur] = useState<Moteur>("api");
  const [fil, setFil] = useState(0);

  return (
    <CopilotKit
      // Le jeton entre dans la cle : changer d'utilisateur, ou renouveler
      // une session expiree, doit repartir d'un fil vide plutot que de
      // poursuivre la discussion de quelqu'un d'autre.
      key={`${moteur}-${fil}-${jeton ? "connecte" : "ouvert"}`}
      runtimeUrl="/api/copilotkit"
      agent={moteur}
      // Le jeton voyage en en-tete jusqu'a notre route, qui le verifie puis
      // le relaie a AgentCore. Il n'est jamais mis dans un cookie : rien ne
      // part donc tout seul vers un autre site.
      headers={jeton ? { Authorization: `Bearer ${jeton}` } : undefined}
      // Sans cet écran de développement, CopilotKit n'affiche pas son propre
      // bandeau d'erreur (« fetch failed », bouton « Show Details ») : le
      // détail reste dans la console et dans les journaux, et l'utilisateur
      // ne voit que la phrase simple de la page (écart E5 du brief). La
      // télémétrie est déjà coupée par les variables d'environnement.
      showDevConsole={false}
    >
      <Discussion
        moteur={moteur}
        choisirMoteur={setMoteur}
        recommencer={() => setFil((n) => n + 1)}
        fil={fil}
        jeton={jeton}
      />
    </CopilotKit>
  );
}
