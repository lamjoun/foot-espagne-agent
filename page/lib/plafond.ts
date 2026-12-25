/**
 * Le plafond de questions par jour.
 *
 * Hypothèse Q4 du brief : 50 questions par jour. Le but n'est pas de limiter
 * l'usage, c'est d'éviter qu'une boucle ou une curiosité fasse grimper la
 * facture sans qu'on s'en aperçoive.
 *
 * Hypothèse Q5, tranchée le 24/12/2026 : un objet par jour dans le bucket
 * existant (aucun service en plus, pas de table DynamoDB), incrémenté sous
 * verrou optimiste. On lit l'objet et son ETag, puis on écrit la nouvelle
 * valeur avec `If-Match` (ou `If-None-Match: *` à la création). Si deux
 * instances Lambda lisent la même valeur, une seule écrit : l'autre reçoit
 * 412 et recommence sur la valeur fraîche. Un verrou à bail serait resté
 * pris si l'instance qui le détient s'arrête.
 *
 * En local, sans `BUCKET_COMPTEUR`, le compteur vit en mémoire : cela suffit
 * pour mettre au point la page. Rien d'autre que ce module ne connaît le
 * mécanisme de stockage.
 */

import { AwsClient } from "aws4fetch";

const PLAFOND = Number(process.env.PLAFOND_QUESTIONS_PAR_JOUR ?? 50);
const PREFIXE_COMPTEUR = "compteur/";

/** Le jour courant, en heure de Paris : la facturation AWS suit l'UTC, mais
 *  l'utilisateur raisonne en jours locaux. */
function jour(): string {
  return new Date().toLocaleDateString("fr-CA", { timeZone: "Europe/Paris" });
}

export type Verdict = {
  autorise: boolean;
  utilisees: number;
  plafond: number;
  message?: string;
};

export type EtatObjet = { utilisees: number; etag: string | null };

/** Le magasin d'un objet compteur : lire, puis écrire conditionnellement. */
export type Magasin = {
  lire(cle: string): Promise<EtatObjet>;
  /** Rend vrai si l'écriture a été acceptée, faux sur conflit (412). */
  ecrire(cle: string, utilisees: number, etag: string | null): Promise<boolean>;
};

const REGION = process.env.AWS_REGION ?? "eu-west-3";
const BUCKET = (process.env.BUCKET_COMPTEUR ?? "").trim();
const ESSAIS = 8;

function magasinS3(nom: string): Magasin {
  const client = new AwsClient({
    accessKeyId: process.env.AWS_ACCESS_KEY_ID ?? "",
    secretAccessKey: process.env.AWS_SECRET_ACCESS_KEY ?? "",
    sessionToken: process.env.AWS_SESSION_TOKEN,
    service: "s3",
    region: REGION,
  });
  const adresse = (cle: string) =>
    `https://${nom}.s3.${REGION}.amazonaws.com/${cle}`;

  /** Le code HTTP seul ne dit rien ; S3 explique le refus dans son corps.
   *
   *  Constaté le 25/12/2026 : un « HTTP 501 » sans autre indication a coûté
   *  plusieurs essais de diagnostic, alors que la réponse de S3 nomme la
   *  cause. Le corps est tronqué : il tient en quelques lignes de XML, et
   *  l'erreur part dans les journaux, pas vers le navigateur. */
  async function echec(quoi: string, reponse: Response): Promise<Error> {
    let detail = "";
    try {
      detail = (await reponse.text()).replace(/\s+/g, " ").trim().slice(0, 300);
    } catch {
      detail = "(corps illisible)";
    }
    return new Error(
      `${quoi} impossible (HTTP ${reponse.status}) : ${detail || "sans corps"}`,
    );
  }

  return {
    async lire(cle) {
      const reponse = await client.fetch(adresse(cle));
      if (reponse.status === 404) return { utilisees: 0, etag: null };
      if (!reponse.ok) {
        throw await echec("lecture du compteur", reponse);
      }
      const corps = (await reponse.json()) as { utilisees?: unknown };
      const nombre = Number(corps?.utilisees);
      if (!Number.isInteger(nombre) || nombre < 0) {
        throw new Error("compteur illisible");
      }
      return { utilisees: nombre, etag: reponse.headers.get("etag") };
    },

    async ecrire(cle, utilisees, etag) {
      // Le corps part en octets, avec sa longueur annoncée, et non en
      // chaîne de caractères.
      //
      // Constaté le 25/12/2026, et seulement sur AWS : S3 refusait l'écriture
      // par « NotImplemented — A header you provided implies functionality
      // that is not implemented », en nommant l'en-tête « Transfer-Encoding ».
      // Autrement dit, le corps lui arrivait découpé en morceaux, ce que S3
      // n'accepte pas pour un PUT. Le même appel passait depuis le poste :
      // c'est le fetch instrumenté de Next qui reconstruit la requête à
      // partir de son flux, et perd au passage la longueur du corps — faute
      // de quoi un client HTTP n'a d'autre choix que de découper.
      const octets = new TextEncoder().encode(
        JSON.stringify({ utilisees, maj: new Date().toISOString() }),
      );

      const entetes: Record<string, string> = {
        "content-type": "application/json",
        "content-length": String(octets.byteLength),
      };
      // Le verrou optimiste lui-même : S3 refuse l'écriture si l'objet a
      // changé depuis notre lecture.
      if (etag) entetes["if-match"] = etag;
      else entetes["if-none-match"] = "*";

      const reponse = await client.fetch(adresse(cle), {
        method: "PUT",
        headers: entetes,
        body: octets,
      });
      if (reponse.status === 412) return false;
      if (!reponse.ok) {
        throw await echec("écriture du compteur", reponse);
      }
      return true;
    },
  };
}

const compteurs = new Map<string, number>();

/** Magasin en mémoire, utilisé seulement quand `BUCKET_COMPTEUR` est absent. */
const magasinMemoire: Magasin = {
  async lire(cle) {
    return { utilisees: compteurs.get(cle) ?? 0, etag: null };
  },
  async ecrire(cle, utilisees) {
    compteurs.set(cle, utilisees);
    // Les jours passés ne servent plus à rien.
    for (const autre of compteurs.keys()) {
      if (autre !== cle) compteurs.delete(autre);
    }
    return true;
  },
};

function magasinCourant(): Magasin {
  return BUCKET ? magasinS3(BUCKET) : magasinMemoire;
}

function messagePlafond(plafond: number): string {
  return (
    `Le nombre de questions pour aujourd'hui est atteint ` +
    `(${plafond}). Reviens demain.`
  );
}

/** Compte dans un magasin donné, pour les tests comme pour l'appel courant. */
export async function compterDans(
  magasin: Magasin,
  cle: string,
  plafond = PLAFOND,
): Promise<Verdict> {
  for (let essai = 0; essai < ESSAIS; essai++) {
    const { utilisees, etag } = await magasin.lire(cle);
    if (utilisees >= plafond) {
      return {
        autorise: false,
        utilisees,
        plafond,
        message: messagePlafond(plafond),
      };
    }
    if (await magasin.ecrire(cle, utilisees + 1, etag)) {
      return { autorise: true, utilisees: utilisees + 1, plafond };
    }
  }
  // Après plusieurs conflits, on n'accorde pas une question qui n'a pas pu
  // être comptée : l'agent n'est jamais appelé sans incrément accepté.
  return {
    autorise: false,
    utilisees: plafond,
    plafond,
    message:
      "Le compteur de questions est très sollicité. " +
      "Réessaie dans un instant.",
  };
}

export async function etatDans(
  magasin: Magasin,
  cle: string,
  plafond = PLAFOND,
): Promise<Verdict> {
  const { utilisees } = await magasin.lire(cle);
  return { autorise: utilisees < plafond, utilisees, plafond };
}

/** Compte une question et dit si elle est permise. */
export async function compter(): Promise<Verdict> {
  const cle = `${PREFIXE_COMPTEUR}${jour()}.json`;
  return compterDans(magasinCourant(), cle);
}

export async function etat(): Promise<Verdict> {
  const cle = `${PREFIXE_COMPTEUR}${jour()}.json`;
  return etatDans(magasinCourant(), cle);
}
