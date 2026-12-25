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

import { Discussion } from "@/components/Discussion";

export type Moteur = "api" | "bedrock";

export default function Accueil() {
  const [moteur, setMoteur] = useState<Moteur>("api");
  const [fil, setFil] = useState(0);

  return (
    <CopilotKit
      key={`${moteur}-${fil}`}
      runtimeUrl="/api/copilotkit"
      agent={moteur}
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
      />
    </CopilotKit>
  );
}
