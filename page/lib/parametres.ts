/**
 * La configuration Cognito, lue une fois dans SSM et gardée en mémoire.
 *
 * Pourquoi SSM et non des variables d'environnement de la Lambda : les
 * mettre dans l'environnement créait un cycle que Terraform refuse, et il
 * avait raison de le refuser. La Lambda aurait dépendu du client Cognito,
 * qui déclare l'adresse de retour, c'est-à-dire l'URL de la Lambda, qui
 * dépend de la Lambda. SSM casse la boucle : Terraform y dépose les
 * valeurs, la page les lit à l'exécution.
 *
 * Le cache évite un aller-retour SSM par requête. Il est volontairement
 * court-circuité par un échec : si SSM ne répond pas, on ne retient pas
 * « pas de Cognito », sans quoi un incident passager ouvrirait la page.
 */

import { AwsClient } from "aws4fetch";

export type Cognito = {
  region: string;
  poolId: string;
  clientId: string;
  domaine: string;
};

const DUREE_CACHE_MS = 5 * 60 * 1000;
let cache: { valeur: Cognito | null; expire: number } | null = null;

/** Oublie la configuration retenue : pour les tests, et après une bascule. */
export function oublierLaConfig(): void {
  cache = null;
  cacheArn = null;
}

async function lireParametre(
  client: AwsClient,
  region: string,
  nom: string,
): Promise<string | null> {
  const reponse = await client.fetch(`https://ssm.${region}.amazonaws.com/`, {
    method: "POST",
    headers: {
      "content-type": "application/x-amz-json-1.1",
      "x-amz-target": "AmazonSSM.GetParameter",
    },
    body: JSON.stringify({ Name: nom, WithDecryption: false }),
  });
  if (!reponse.ok) {
    // ParameterNotFound en phase 1 : il n'y a simplement pas de Cognito.
    return null;
  }
  const corps = (await reponse.json()) as { Parameter?: { Value?: string } };
  const valeur = corps.Parameter?.Value;
  return typeof valeur === "string" && valeur.trim() ? valeur.trim() : null;
}

let cacheArn: { valeur: string; expire: number } | null = null;

/**
 * L'ARN du runtime AgentCore, lu dans SSM, ou pris dans l'environnement.
 *
 * Même raison que pour Cognito, et c'est le même cycle vu de l'autre bout :
 * le runtime doit nommer le client Cognito (AgentCore refuse un autoriseur
 * JWT sans `allowedClients`), ce client déclare l'adresse de retour -
 * l'URL de la Lambda - et la Lambda connaissait l'ARN du runtime. SSM
 * tranche la boucle.
 *
 * L'environnement reste consulté en premier : la démo locale et les tests
 * n'ont pas de SSM, et une chaîne vide y signifie toujours « pas d'AWS,
 * l'agent tourne sur le poste ».
 */
export async function lireArnAgent(
  options: {
    env?: Record<string, string | undefined>;
    maintenant?: number;
  } = {},
): Promise<string> {
  const env = options.env ?? process.env;
  const direct = (env.AGENTCORE_ARN ?? "").trim();
  if (direct) return direct;

  const maintenant = options.maintenant ?? Date.now();
  if (cacheArn && cacheArn.expire > maintenant) return cacheArn.valeur;

  const prefixe = (env.SSM_PREFIXE ?? "").trim().replace(/\/+$/, "");
  if (!prefixe) return "";

  const region = env.AWS_REGION ?? "eu-west-3";
  const client = new AwsClient({
    accessKeyId: env.AWS_ACCESS_KEY_ID ?? "",
    secretAccessKey: env.AWS_SECRET_ACCESS_KEY ?? "",
    sessionToken: env.AWS_SESSION_TOKEN,
    service: "ssm",
    region,
  });

  const valeur =
    (await lireParametre(client, region, `${prefixe}/agentcore-arn`)) ?? "";
  // Un echec n'est pas mis en cache : retenir « pas d'agent » ferait
  // repondre la page comme en local, sur un serveur qui n'existe pas.
  if (valeur) cacheArn = { valeur, expire: maintenant + DUREE_CACHE_MS };
  return valeur;
}

/**
 * La configuration du pool, ou `null` en phase 1 (page ouverte).
 */
export async function lireCognito(
  options: {
    env?: Record<string, string | undefined>;
    maintenant?: number;
  } = {},
): Promise<Cognito | null> {
  const env = options.env ?? process.env;
  const maintenant = options.maintenant ?? Date.now();
  if (cache && cache.expire > maintenant) return cache.valeur;

  const prefixe = (env.SSM_PREFIXE ?? "").trim().replace(/\/+$/, "");
  if (!prefixe) return null;

  const region = env.AWS_REGION ?? "eu-west-3";
  const client = new AwsClient({
    accessKeyId: env.AWS_ACCESS_KEY_ID ?? "",
    secretAccessKey: env.AWS_SECRET_ACCESS_KEY ?? "",
    sessionToken: env.AWS_SESSION_TOKEN,
    service: "ssm",
    region,
  });

  const [poolId, clientId, domaine] = await Promise.all(
    (["pool", "client", "domaine"] as const).map((suffixe) =>
      lireParametre(client, region, `${prefixe}/page-cognito-${suffixe}`),
    ),
  );

  const valeur =
    poolId && clientId && domaine
      ? { region, poolId, clientId, domaine }
      : null;
  cache = { valeur, expire: maintenant + DUREE_CACHE_MS };
  return valeur;
}
