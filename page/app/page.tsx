"use client";

/**
 * L''enveloppe CopilotKit. Elle pointe vers la route interne, qui relaie vers
 * l''agent : la page ne connaît jamais l''adresse de l''agent elle-même.
 */

import { CopilotKit } from "@copilotkit/react-core";

import { Discussion } from "@/components/Discussion";

export default function Accueil() {
  return (
    <CopilotKit runtimeUrl="/api/copilotkit" agent="foot">
      <Discussion />
    </CopilotKit>
  );
}