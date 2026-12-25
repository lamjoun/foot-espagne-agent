/**
 * La vérification du jeton Cognito, côté serveur.
 *
 * Pourquoi la faire nous-mêmes alors qu'AgentCore vérifie déjà le jeton : le
 * runtime protège l'agent, pas la page. Sans contrôle ici, `/api/plafond`
 * resterait lisible par n'importe qui, et surtout `/api/copilotkit`
 * accepterait une question sans jeton - la Lambda signerait alors l'appel
 * avec son propre rôle, et la connexion ne servirait plus à rien. Le brief
 * le disait déjà : vérifier le jeton **à chaque appel**.
 *
 * Pourquoi sans bibliothèque : une image Lambda de plus de 400 Mo n'a pas
 * besoin d'un paquet de plus pour trois opérations que WebCrypto sait faire.
 * On lit l'en-tête, on retrouve la clé publique du pool, on vérifie la
 * signature RS256, puis les quelques champs qui comptent.
 *
 * Ce qui est vérifié, et pourquoi chaque point : la signature (le jeton
 * vient bien du pool), l'émetteur (c'est notre pool et pas un autre),
 * l'expiration (un jeton volé ne vaut qu'une heure), l'usage (`token_use`,
 * pour ne pas accepter un jeton d'identité là où on attend un jeton
 * d'accès), et le client (le jeton d'une autre application du même pool
 * n'ouvre pas celle-ci).
 */

export type Cognito = {
  region: string;
  poolId: string;
  clientId: string;
};

export type Jeton = {
  sujet: string;
  expire: number;
  client: string;
};

type Cle = { kid: string; cle: CryptoKey };

/** Les clés publiques changent rarement : les relire à chaque appel ferait
 * un aller-retour réseau par question, pour rien. Une heure suffit. */
const DUREE_CACHE_MS = 60 * 60 * 1000;
let cache: { url: string; expire: number; cles: Cle[] } | null = null;

export class JetonRefuse extends Error {}

function base64UrlVersOctets(valeur: string): Uint8Array<ArrayBuffer> {
  const base64 = valeur.replace(/-/g, "+").replace(/_/g, "/");
  const complet = base64.padEnd(base64.length + ((4 - (base64.length % 4)) % 4), "=");
  const binaire = atob(complet);
  // Le tampon est declare explicitement : sans cela TypeScript laisse
  // planer un SharedArrayBuffer, que WebCrypto n'accepte pas.
  const octets = new Uint8Array(new ArrayBuffer(binaire.length));
  for (let i = 0; i < binaire.length; i += 1) octets[i] = binaire.charCodeAt(i);
  return octets;
}

function base64UrlVersObjet(valeur: string): Record<string, unknown> {
  return JSON.parse(new TextDecoder().decode(base64UrlVersOctets(valeur)));
}

export function adresseJwks(cognito: Cognito): string {
  return (
    `https://cognito-idp.${cognito.region}.amazonaws.com/` +
    `${cognito.poolId}/.well-known/jwks.json`
  );
}

export function emetteur(cognito: Cognito): string {
  return `https://cognito-idp.${cognito.region}.amazonaws.com/${cognito.poolId}`;
}

async function clesDuPool(
  cognito: Cognito,
  chercher: typeof fetch = fetch,
  maintenant: number = Date.now(),
): Promise<Cle[]> {
  const url = adresseJwks(cognito);
  if (cache && cache.url === url && cache.expire > maintenant) return cache.cles;

  const reponse = await chercher(url);
  if (!reponse.ok) {
    throw new JetonRefuse(`clés publiques illisibles (${reponse.status})`);
  }
  const corps = (await reponse.json()) as { keys?: JsonWebKey[] };
  const cles: Cle[] = [];
  for (const jwk of corps.keys ?? []) {
    const kid = (jwk as { kid?: string }).kid;
    if (!kid) continue;
    cles.push({
      kid,
      cle: await crypto.subtle.importKey(
        "jwk",
        jwk,
        { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
        false,
        ["verify"],
      ),
    });
  }
  cache = { url, expire: maintenant + DUREE_CACHE_MS, cles };
  return cles;
}

/** Vide le cache des clés : utile aux tests, et après un changement de pool. */
export function oublierLesCles(): void {
  cache = null;
}

/**
 * Vérifie un jeton d'accès Cognito. Lève `JetonRefuse` avec un motif lisible.
 */
export async function verifierJeton(
  jeton: string,
  cognito: Cognito,
  options: { chercher?: typeof fetch; maintenant?: number } = {},
): Promise<Jeton> {
  const maintenant = options.maintenant ?? Date.now();
  const morceaux = jeton.split(".");
  if (morceaux.length !== 3) throw new JetonRefuse("jeton mal formé");

  const [enteteBrute, charge, signature] = morceaux;
  const entete = base64UrlVersObjet(enteteBrute) as { kid?: string; alg?: string };
  if (entete.alg !== "RS256") {
    throw new JetonRefuse(`algorithme refusé (${entete.alg ?? "absent"})`);
  }

  const cles = await clesDuPool(cognito, options.chercher ?? fetch, maintenant);
  const cle = cles.find((c) => c.kid === entete.kid);
  if (!cle) throw new JetonRefuse("clé de signature inconnue");

  const valide = await crypto.subtle.verify(
    "RSASSA-PKCS1-v1_5",
    cle.cle,
    base64UrlVersOctets(signature),
    new TextEncoder().encode(`${enteteBrute}.${charge}`),
  );
  if (!valide) throw new JetonRefuse("signature invalide");

  const corps = base64UrlVersObjet(charge) as {
    iss?: string;
    exp?: number;
    token_use?: string;
    client_id?: string;
    sub?: string;
  };

  if (corps.iss !== emetteur(cognito)) throw new JetonRefuse("émetteur inattendu");
  if (typeof corps.exp !== "number" || corps.exp * 1000 <= maintenant) {
    throw new JetonRefuse("jeton expiré");
  }
  if (corps.token_use !== "access") {
    throw new JetonRefuse(`usage inattendu (${corps.token_use ?? "absent"})`);
  }
  if (corps.client_id !== cognito.clientId) {
    throw new JetonRefuse("jeton émis pour une autre application");
  }

  return {
    sujet: String(corps.sub ?? ""),
    expire: corps.exp,
    client: corps.client_id,
  };
}

/** Le jeton porté par l'en-tête `Authorization: Bearer …`, s'il y en a un. */
export function jetonDeLEntete(entete: string | null): string | null {
  if (!entete) return null;
  const [schema, valeur] = entete.split(/\s+/, 2);
  if (!valeur || schema.toLowerCase() !== "bearer") return null;
  return valeur.trim() || null;
}
