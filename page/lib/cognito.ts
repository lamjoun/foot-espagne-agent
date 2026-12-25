/**
 * La connexion de l'utilisateur, côté navigateur.
 *
 * Le flux retenu est « code + PKCE » sur le domaine hébergé de Cognito :
 * la page n'affiche jamais de champ mot de passe, elle envoie la personne
 * sur l'écran de Cognito et récupère un code au retour. Deux raisons de
 * préférer cela à un formulaire maison : une page publique ne peut pas
 * garder de secret - d'où PKCE, qui remplace le secret client par une
 * preuve à usage unique - et l'écran de Cognito traite seul le premier mot
 * de passe, l'oubli et le renouvellement, qu'il faudrait sinon réécrire.
 *
 * Où vivent les jetons : dans `sessionStorage`, donc effacés à la fermeture
 * de l'onglet, et jamais dans un cookie - ce qui ferme la porte aux
 * requêtes forgées depuis un autre site, puisque rien n'est envoyé
 * automatiquement par le navigateur.
 */

export type Cognito = {
  region: string;
  poolId: string;
  clientId: string;
  domaine: string;
};

export type Session = {
  jeton: string;
  rafraichir?: string;
  expire: number;
};

const CLE_SESSION = "foot-espagne.session";
const CLE_PREUVE = "foot-espagne.preuve";
// On rafraîchit un peu avant l'échéance : un jeton qui expire pendant que
// la question voyage donnerait un refus incompréhensible.
const MARGE_MS = 60_000;

function alea(octets = 32): string {
  const tirage = new Uint8Array(octets);
  crypto.getRandomValues(tirage);
  return enBase64Url(tirage);
}

function enBase64Url(octets: Uint8Array): string {
  let binaire = "";
  octets.forEach((o) => {
    binaire += String.fromCharCode(o);
  });
  return btoa(binaire).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export async function empreinte(verificateur: string): Promise<string> {
  const condense = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(verificateur),
  );
  return enBase64Url(new Uint8Array(condense));
}

export function adresseRetour(): string {
  // Sans le chemin ni la requête : l'adresse doit correspondre exactement à
  // celle déclarée dans Terraform (`callback_urls`).
  return `${window.location.origin}/`;
}

/** L'adresse de l'écran de connexion, avec la preuve PKCE déjà rangée. */
export async function adresseConnexion(cognito: Cognito): Promise<string> {
  const verificateur = alea();
  const etat = alea(16);
  sessionStorage.setItem(
    CLE_PREUVE,
    JSON.stringify({ verificateur, etat }),
  );
  const parametres = new URLSearchParams({
    response_type: "code",
    client_id: cognito.clientId,
    redirect_uri: adresseRetour(),
    scope: "openid email profile",
    state: etat,
    code_challenge: await empreinte(verificateur),
    code_challenge_method: "S256",
  });
  return `${cognito.domaine}/oauth2/authorize?${parametres}`;
}

export function adresseDeconnexion(cognito: Cognito): string {
  const parametres = new URLSearchParams({
    client_id: cognito.clientId,
    logout_uri: adresseRetour(),
  });
  return `${cognito.domaine}/logout?${parametres}`;
}

type ReponseJetons = {
  access_token?: string;
  refresh_token?: string;
  expires_in?: number;
};

function sessionDepuis(corps: ReponseJetons, maintenant: number): Session | null {
  if (!corps.access_token) return null;
  return {
    jeton: corps.access_token,
    rafraichir: corps.refresh_token,
    expire: maintenant + (corps.expires_in ?? 3600) * 1000,
  };
}

/**
 * Échange le code reçu au retour contre des jetons.
 *
 * `etatRecu` est comparé à celui qu'on avait rangé : sans cette
 * vérification, un tiers pourrait faire aboutir sa propre connexion dans
 * l'onglet de quelqu'un d'autre.
 */
export async function echangerLeCode(
  cognito: Cognito,
  code: string,
  etatRecu: string | null,
  options: { chercher?: typeof fetch; maintenant?: number } = {},
): Promise<Session> {
  const range = sessionStorage.getItem(CLE_PREUVE);
  sessionStorage.removeItem(CLE_PREUVE);
  if (!range) throw new Error("Connexion expirée : recommence.");
  const { verificateur, etat } = JSON.parse(range) as {
    verificateur: string;
    etat: string;
  };
  if (!etatRecu || etatRecu !== etat) {
    throw new Error("Réponse de connexion inattendue : recommence.");
  }

  const chercher = options.chercher ?? fetch;
  const reponse = await chercher(`${cognito.domaine}/oauth2/token`, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code",
      client_id: cognito.clientId,
      code,
      redirect_uri: adresseRetour(),
      code_verifier: verificateur,
    }),
  });
  if (!reponse.ok) throw new Error("La connexion a échoué.");
  const session = sessionDepuis(
    (await reponse.json()) as ReponseJetons,
    options.maintenant ?? Date.now(),
  );
  if (!session) throw new Error("La connexion n'a rien renvoyé d'utilisable.");
  return session;
}

export async function renouveler(
  cognito: Cognito,
  session: Session,
  options: { chercher?: typeof fetch; maintenant?: number } = {},
): Promise<Session | null> {
  if (!session.rafraichir) return null;
  const chercher = options.chercher ?? fetch;
  const reponse = await chercher(`${cognito.domaine}/oauth2/token`, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "refresh_token",
      client_id: cognito.clientId,
      refresh_token: session.rafraichir,
    }),
  });
  if (!reponse.ok) return null;
  const neuve = sessionDepuis(
    (await reponse.json()) as ReponseJetons,
    options.maintenant ?? Date.now(),
  );
  // Cognito ne renvoie pas de nouveau jeton de rafraîchissement : on garde
  // le précédent, sans quoi la session ne survivrait qu'une heure.
  return neuve ? { ...neuve, rafraichir: session.rafraichir } : null;
}

export function valide(session: Session | null, maintenant = Date.now()): boolean {
  return Boolean(session && session.expire - MARGE_MS > maintenant);
}

export function lireSession(): Session | null {
  try {
    const brut = sessionStorage.getItem(CLE_SESSION);
    return brut ? (JSON.parse(brut) as Session) : null;
  } catch {
    return null;
  }
}

export function ecrireSession(session: Session | null): void {
  if (session) sessionStorage.setItem(CLE_SESSION, JSON.stringify(session));
  else sessionStorage.removeItem(CLE_SESSION);
}
