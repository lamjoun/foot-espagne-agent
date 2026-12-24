/**
 * Le point de passage entre la page et l'agent.
 *
 * CopilotKit parle le protocole AG-UI ; l'agent l'expose sur /invocations.
 * Cette route ne fait donc que relayer, en ajoutant deux choses qui lui
 * reviennent : le comptage des questions, et un message d'erreur lisible.
 *
 * Ce qu'il reste à ajouter avant la mise en ligne, et qui n'a pas de sens en
 * local faute de Cognito : la vérification du jeton à CHAQUE appel, y compris
 * sur cette route. L'adresse de la page est publique par nature, puisque
 * l'écran de connexion doit être joignable.
 */

import {
  CopilotRuntime,
  ExperimentalEmptyAdapter,
  copilotRuntimeNextJSAppRouterEndpoint,
} from "@copilotkit/runtime";
import { HttpAgent } from "@ag-ui/client";
import { NextRequest, NextResponse } from "next/server";

import { compter } from "@/lib/plafond";

const ADRESSE_AGENT =
  process.env.AGENT_URL ?? "http://127.0.0.1:8080/invocations";

/**
 * Les modèles proposés à l'écran. Chacun a son chemin côté agent, et c'est
 * le chemin que la page choisit — jamais un nom de modèle. La liste est donc
 * fermée : un visiteur ne peut pas réclamer un modèle que nous n'avons pas
 * déclaré, ni faire grimper la facture en demandant le plus gros.
 */
const MODELES = (process.env.MODELES_PAGE ?? "api,bedrock")
  .split(",")
  .map((cle) => cle.trim())
  .filter((cle) => /^[a-z0-9_]+$/i.test(cle));

const execution = new CopilotRuntime({
  agents: Object.fromEntries(
    MODELES.map((cle) => [
      // Le nom est repris tel quel par la page, dans <CopilotKit agent="...">.
      cle,
      new HttpAgent({ url: `${ADRESSE_AGENT}/${cle}` }),
    ]),
  ),
});

/**
 * Chaque chargement de page émet plusieurs appels à cette route qui ne sont
 * pas des questions : `info` pour l'inventaire des agents, `agent/connect`
 * pour ouvrir le fil. Les compter viderait le plafond sans qu'une seule
 * question soit posée. Seul `agent/run` fait travailler le modèle, donc seul
 * `agent/run` est décompté — constaté sur les appels réels de la page.
 */
async function estUneQuestion(requete: NextRequest): Promise<boolean> {
  try {
    const corps = await requete.clone().json();
    return corps?.method === "agent/run";
  } catch {
    // Corps illisible : ce n'est de toute façon pas une question valable.
    return false;
  }
}

export const POST = async (requete: NextRequest) => {
  const verdict = (await estUneQuestion(requete))
    ? compter()
    : { autorise: true, utilisees: 0, plafond: 0 };

  if (!verdict.autorise) {
    // L'agent n'est pas appelé du tout : c'est tout l'intérêt du plafond.
    return NextResponse.json(
      { error: verdict.message, plafond: verdict.plafond },
      { status: 429 },
    );
  }

  try {
    const { handleRequest } = copilotRuntimeNextJSAppRouterEndpoint({
      runtime: execution,
      serviceAdapter: new ExperimentalEmptyAdapter(),
      endpoint: "/api/copilotkit",
    });
    return await handleRequest(requete);
  } catch (erreur) {
    // Écart E5 du brief : message simple à l'écran, détail dans les journaux.
    console.error("echec de l'appel a l'agent", erreur);
    return NextResponse.json(
      {
        error:
          "Je n'arrive pas à joindre l'agent pour le moment. " +
          "Réessaie dans un instant.",
      },
      { status: 502 },
    );
  }
};
