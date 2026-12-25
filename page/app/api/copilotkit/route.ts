/**
 * Le point de passage entre la page et l'agent.
 *
 * CopilotKit parle le protocole AG-UI ; l'agent l'expose sur /invocations.
 * Cette route ne fait donc que relayer, en ajoutant ce qui lui revient : le
 * comptage des questions, et un message d'erreur lisible.
 *
 * Deux façons de joindre l'agent :
 *   - en local, `AGENT_URL` pointe vers agent/serveur.py, et chaque modèle a
 *     son chemin /invocations/<clé> ;
 *   - en ligne, l'URL d'invocation d'AgentCore ne porte qu'un chemin,
 *     /invocations. Le modèle voyage alors dans l'en-tête
 *     X-Amzn-Bedrock-AgentCore-Runtime-Custom-Modele, autorisé par Terraform
 *     (request_header_configuration), et la requête est signée SigV4 par le
 *     rôle de la Lambda page (phase 1, sans Cognito). En phase 2, le jeton
 *     Cognito reçu de la page est transmis tel quel à AgentCore, qui le
 *     vérifie lui-même.
 *
 * Ce qu'il reste à ajouter pour la phase 2, faute de Cognito aujourd'hui :
 * l'écran de connexion et la vérification du jeton à CHAQUE appel, y compris
 * sur cette route. L'adresse de la page est publique par nature, puisque
 * l'écran de connexion doit être joignable.
 */

import {
  CopilotRuntime,
  ExperimentalEmptyAdapter,
  copilotRuntimeNextJSAppRouterEndpoint,
} from "@copilotkit/runtime";
import { HttpAgent } from "@ag-ui/client";
import { AwsClient } from "aws4fetch";
import { createHash, randomUUID } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import { controler, refuse } from "@/lib/garde";
import { lireArnAgent } from "@/lib/parametres";
import { compter } from "@/lib/plafond";

const ADRESSE_AGENT =
  process.env.AGENT_URL ?? "http://127.0.0.1:8080/invocations";

const REGION = process.env.AWS_REGION ?? "eu-west-3";
const QUALIFICATEUR = (process.env.AGENTCORE_QUALIFIER ?? "").trim();
const MODE_AUTH = process.env.AGENTCORE_AUTH ?? "sigv4";

const ENTETE_MODELE = "X-Amzn-Bedrock-AgentCore-Runtime-Custom-Modele";
const ENTETE_SESSION = "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id";

/**
 * Les modèles proposés à l'écran. Chacun a sa clé côté agent, et c'est la
 * clé que la page choisit - jamais un nom de modèle. La liste est donc
 * fermée : un visiteur ne peut pas réclamer un modèle que nous n'avons pas
 * déclaré, ni faire grimper la facture en demandant le plus gros.
 */
const MODELES = (process.env.MODELES_PAGE ?? "api,bedrock")
  .split(",")
  .map((cle) => cle.trim())
  .filter((cle) => /^[a-z0-9_]+$/i.test(cle));

/** L'URL d'invocation d'un runtime AgentCore (l'ARN est encodé). */
function urlAgentCore(arn: string): string {
  const base =
    `https://bedrock-agentcore.${REGION}.amazonaws.com/runtimes/` +
    `${encodeURIComponent(arn)}/invocations`;
  return QUALIFICATEUR
    ? `${base}?qualifier=${encodeURIComponent(QUALIFICATEUR)}`
    : base;
}

/**
 * L'identifiant de session AgentCore, stable pour un fil de discussion.
 * AgentCore exige au moins 33 caractères ; un condensé SHA-256 en fait 69.
 */
function sessionAgentCore(threadId: string): string {
  return `foot-${createHash("sha256").update(threadId).digest("hex")}`;
}

/** Retrouve le fil AG-UI dans le corps, ou en invente un. */
function lireThreadId(corps: BodyInit | null | undefined): string {
  if (typeof corps === "string") {
    try {
      const objet = JSON.parse(corps) as { threadId?: unknown };
      if (typeof objet?.threadId === "string" && objet.threadId) {
        return objet.threadId;
      }
    } catch {
      // Corps illisible : un identifiant neuf fera l'affaire.
    }
  }
  return randomUUID();
}

let signeur: AwsClient | null = null;

function agentPour(cle: string, arn: string, jeton?: string): HttpAgent {
  if (!arn) {
    // En local, la clé désigne directement le chemin du serveur.
    return new HttpAgent({ url: `${ADRESSE_AGENT}/${cle}` });
  }

  const entetes: Record<string, string> = { [ENTETE_MODELE]: cle };
  if (jeton) entetes.Authorization = jeton;

  return new HttpAgent({
    url: urlAgentCore(arn),
    headers: entetes,
    fetch: async (url, init) => {
      const entetesRequete = new Headers(init.headers);
      entetesRequete.set(
        ENTETE_SESSION,
        sessionAgentCore(lireThreadId(init.body)),
      );

      if (jeton) {
        // Phase 2 : AgentCore vérifie lui-même le jeton Cognito.
        return fetch(url, { ...init, headers: entetesRequete });
      }

      // Phase 1 : la Lambda signe avec son rôle d'exécution.
      signeur ??= new AwsClient({
        accessKeyId: process.env.AWS_ACCESS_KEY_ID ?? "",
        secretAccessKey: process.env.AWS_SECRET_ACCESS_KEY ?? "",
        sessionToken: process.env.AWS_SESSION_TOKEN,
        service: "bedrock-agentcore",
        region: REGION,
      });
      return signeur.fetch(url, { ...init, headers: entetesRequete });
    },
  });
}

function execution(arn: string, jeton?: string): CopilotRuntime {
  return new CopilotRuntime({
    agents: Object.fromEntries(
      // Le nom est repris tel quel par la page, dans <CopilotKit agent="...">.
      MODELES.map((cle) => [cle, agentPour(cle, arn, jeton)]),
    ),
  });
}

/**
 * Chaque chargement de page émet plusieurs appels à cette route qui ne sont
 * pas des questions : `info` pour l'inventaire des agents, `agent/connect`
 * pour ouvrir le fil. Les compter viderait le plafond sans qu'une seule
 * question soit posée. Seul `agent/run` fait travailler le modèle, donc seul
 * `agent/run` est décompté - constaté sur les appels réels de la page.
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

/** En phase 2, le jeton Cognito arrive en « Authorization: Bearer ... ». */
function jetonCognito(requete: NextRequest): string | undefined {
  if (MODE_AUTH !== "jeton") return undefined;
  const entete = requete.headers.get("authorization") ?? "";
  return /^Bearer\s+\S+$/i.test(entete) ? entete : undefined;
}

export const POST = async (requete: NextRequest) => {
  const jeton = jetonCognito(requete);
  // Presence ET validite. La version precedente se contentait de constater
  // qu'un en-tete existait : n'importe quelle chaine ouvrait la porte, et
  // AgentCore aurait refuse plus loin, sans que la page sache dire pourquoi.
  // On verifie donc la signature, l'emetteur, l'expiration et le client.
  const verdict = await controler(requete);
  const motif = refuse(verdict);
  if (motif) {
    return NextResponse.json(
      { error: `${motif} Connecte-toi pour poser une question.` },
      { status: 401 },
    );
  }
  // L'ARN vient de SSM sur AWS, de l'environnement en local, et reste vide
  // quand l'agent tourne sur le poste (voir lib/parametres.ts).
  const arn = await lireArnAgent();
  if (MODE_AUTH === "jeton" && arn && !jeton) {
    return NextResponse.json(
      { error: "Connexion requise pour poser une question." },
      { status: 401 },
    );
  }

  try {
    const verdict = (await estUneQuestion(requete))
      ? await compter()
      : { autorise: true, utilisees: 0, plafond: 0 };

    if (!verdict.autorise) {
      // L'agent n'est pas appelé du tout : c'est tout l'intérêt du plafond.
      return NextResponse.json(
        { error: verdict.message, plafond: verdict.plafond },
        { status: 429 },
      );
    }

    const { handleRequest } = copilotRuntimeNextJSAppRouterEndpoint({
      runtime: execution(arn, jeton),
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
