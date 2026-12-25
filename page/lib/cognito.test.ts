/**
 * Tests du flux de connexion, côté navigateur.
 *
 * On vérifie surtout ce qui protège : la preuve PKCE est bien un condensé
 * SHA-256 du vérificateur, et un retour dont l'état ne correspond pas est
 * refusé — c'est ce contrôle qui empêche qu'une connexion étrangère
 * aboutisse dans l'onglet de quelqu'un d'autre.
 */

import assert from "node:assert/strict";
import { describe, it, beforeEach } from "node:test";

import {
  adresseConnexion,
  adresseDeconnexion,
  echangerLeCode,
  empreinte,
  renouveler,
  valide,
  type Cognito,
} from "./cognito.ts";

const COGNITO: Cognito = {
  region: "eu-west-3",
  poolId: "eu-west-3_X",
  clientId: "client-1",
  domaine: "https://foot.auth.eu-west-3.amazoncognito.com",
};

/** Le strict minimum de navigateur dont ces fonctions ont besoin. */
function simulerNavigateur() {
  const magasin = new Map<string, string>();
  (globalThis as Record<string, unknown>).sessionStorage = {
    getItem: (c: string) => magasin.get(c) ?? null,
    setItem: (c: string, v: string) => void magasin.set(c, v),
    removeItem: (c: string) => void magasin.delete(c),
  };
  (globalThis as Record<string, unknown>).window = {
    location: { origin: "https://page.exemple" },
  };
  return magasin;
}

function reponse(corps: unknown, ok = true): typeof fetch {
  return (async () =>
    ({ ok, status: ok ? 200 : 400, json: async () => corps }) as unknown as Response) as unknown as typeof fetch;
}

describe("connexion", () => {
  beforeEach(() => simulerNavigateur());

  it("construit une adresse de connexion avec PKCE", async () => {
    const adresse = new URL(await adresseConnexion(COGNITO));
    const p = adresse.searchParams;
    assert.equal(adresse.origin + adresse.pathname, `${COGNITO.domaine}/oauth2/authorize`);
    assert.equal(p.get("response_type"), "code");
    assert.equal(p.get("client_id"), "client-1");
    assert.equal(p.get("code_challenge_method"), "S256");
    assert.equal(p.get("redirect_uri"), "https://page.exemple/");
    assert.ok((p.get("code_challenge") ?? "").length > 20);
    // Jamais de « + », « / » ni « = » : l'encodage doit être base64url.
    assert.doesNotMatch(p.get("code_challenge") ?? "", /[+/=]/);
  });

  it("l'empreinte est bien le condensé du vérificateur", async () => {
    // Vecteur connu de la norme PKCE (RFC 7636, annexe B).
    assert.equal(
      await empreinte("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"),
      "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
    );
  });

  it("refuse un retour dont l'état ne correspond pas", async () => {
    await adresseConnexion(COGNITO);
    await assert.rejects(
      echangerLeCode(COGNITO, "le-code", "un-autre-etat", {
        chercher: reponse({ access_token: "jamais" }),
      }),
      /inattendue/,
    );
  });

  it("refuse un retour alors qu'aucune connexion n'a été demandée", async () => {
    await assert.rejects(
      echangerLeCode(COGNITO, "le-code", "etat", { chercher: reponse({}) }),
      /expirée/,
    );
  });

  it("échange le code quand l'état correspond", async () => {
    const adresse = new URL(await adresseConnexion(COGNITO));
    const session = await echangerLeCode(
      COGNITO,
      "le-code",
      adresse.searchParams.get("state"),
      {
        chercher: reponse({
          access_token: "jeton",
          refresh_token: "renouveau",
          expires_in: 3600,
        }),
        maintenant: 1_000,
      },
    );
    assert.equal(session.jeton, "jeton");
    assert.equal(session.expire, 1_000 + 3_600_000);
  });

  it("garde le jeton de renouvellement, que Cognito ne renvoie pas", async () => {
    const neuve = await renouveler(
      COGNITO,
      { jeton: "vieux", rafraichir: "renouveau", expire: 0 },
      { chercher: reponse({ access_token: "neuf", expires_in: 3600 }), maintenant: 0 },
    );
    assert.equal(neuve?.jeton, "neuf");
    assert.equal(neuve?.rafraichir, "renouveau");
  });

  it("considère expirée une session qui expire dans moins d'une minute", () => {
    assert.equal(valide({ jeton: "j", expire: 100_000 }, 0), true);
    assert.equal(valide({ jeton: "j", expire: 30_000 }, 0), false);
    assert.equal(valide(null), false);
  });

  it("construit l'adresse de déconnexion", () => {
    const adresse = new URL(adresseDeconnexion(COGNITO));
    assert.equal(adresse.pathname, "/logout");
    assert.equal(adresse.searchParams.get("logout_uri"), "https://page.exemple/");
  });
});
