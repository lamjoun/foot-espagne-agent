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
 */

import { CopilotKit } from "@copilotkit/react-core";
import { useState } from "react";

import { Discussion } from "@/components/Discussion";

export type Moteur = "api" | "bedrock";

export default function Accueil() {
  const [moteur, setMoteur] = useState<Moteur>("api");

  return (
    <CopilotKit key={moteur} runtimeUrl="/api/copilotkit" agent={moteur}>
      <Discussion moteur={moteur} choisirMoteur={setMoteur} />
    </CopilotKit>
  );
}
