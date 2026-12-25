/**
 * Tests de la vérification du jeton Cognito.
 *
 * Les jetons sont **réellement signés**, avec une paire de clés RSA tirée
 * pour le test : vérifier une signature avec un simulacre de signature ne
 * prouverait rien, et c'est précisément le contrôle dont tout le reste
 * dépend. Chaque cas de refus correspond à une attaque ou à une méprise
 * plausible : jeton d'un autre pool, d'une autre application, périmé, mal
 * formé, ou signé par une clé qu'on ne connaît pas.
 */

import assert from "node:assert/strict";
import { describe, it, beforeEach } from "node:test";

import {
  JetonRefuse,
  adresseJwks,
  emetteur,
  jetonDeLEntete,
  oublierLesCles,
  verifierJeton,
  type Cognito,
} from "./jeton.ts";

const COGNITO: Cognito = {
  region: "eu-west-3",
  poolId: "eu-west-3_AbCdEf123",
  clientId: "1234567890abcdef",
};

function enBase64Url(donnees: Uint8Array | string): string {
  const octets =
    typeof donnees === "string" ? new TextEncoder().encode(donnees) : donnees;
  return Buffer.from(octets).toString("base64url");
}

async function paire() {
  return crypto.subtle.generateKey(
    {
      name: "RSASSA-PKCS1-v1_5",
      modulusLength: 2048,
      publicExponent: new Uint8Array([1, 0, 1]),
      hash: "SHA-256",
    },
    true,
    ["sign", "verify"],
  );
}

async function signer(
  cle: CryptoKey,
  kid: string,
  charge: Record<string, unknown>,
): Promise<string> {
  const entete = enBase64Url(JSON.stringify({ alg: "RS256", kid }));
  const corps = enBase64Url(JSON.stringify(charge));
  const signature = await crypto.subtle.sign(
    "RSASSA-PKCS1-v1_5",
    cle,
    new TextEncoder().encode(`${entete}.${corps}`),
  );
  return `${entete}.${corps}.${enBase64Url(new Uint8Array(signature))}`;
}

async function jwksDe(publique: CryptoKey, kid: string) {
  const jwk = await crypto.subtle.exportKey("jwk", publique);
  return { keys: [{ ...jwk, kid, alg: "RS256", use: "sig" }] };
}

function chercheurRendant(corps: unknown, ok = true): typeof fetch {
  return (async () =>
    ({
      ok,
      status: ok ? 200 : 500,
      json: async () => corps,
    }) as unknown as Response) as unknown as typeof fetch;
}

function chargeValide(maintenant: number) {
  return {
    iss: emetteur(COGNITO),
    exp: Math.floor(maintenant / 1000) + 3600,
    token_use: "access",
    client_id: COGNITO.clientId,
    sub: "utilisateur-1",
  };
}

describe("verifierJeton", () => {
  beforeEach(() => oublierLesCles());

  it("accepte un jeton correctement signé par le pool", async () => {
    const { privateKey, publicKey } = await paire();
    const maintenant = Date.now();
    const jeton = await signer(privateKey, "k1", chargeValide(maintenant));

    const verifie = await verifierJeton(jeton, COGNITO, {
      chercher: chercheurRendant(await jwksDe(publicKey, "k1")),
      maintenant,
    });
    assert.equal(verifie.sujet, "utilisateur-1");
  });

  it("refuse un jeton signé par une autre clé", async () => {
    const vraie = await paire();
    const pirate = await paire();
    const maintenant = Date.now();
    // Même identifiant de clé, mais signé avec une clé qui n'est pas celle
    // du pool : c'est le cas du jeton fabriqué de toutes pièces.
    const jeton = await signer(pirate.privateKey, "k1", chargeValide(maintenant));

    await assert.rejects(
      verifierJeton(jeton, COGNITO, {
        chercher: chercheurRendant(await jwksDe(vraie.publicKey, "k1")),
        maintenant,
      }),
      (erreur: Error) => erreur instanceof JetonRefuse && /signature/.test(erreur.message),
    );
  });

  it("refuse un jeton périmé, d'un autre émetteur, d'un autre client, ou d'un autre usage", async () => {
    const { privateKey, publicKey } = await paire();
    const maintenant = Date.now();
    const jwks = await jwksDe(publicKey, "k1");

    const cas: Array<[string, Record<string, unknown>, RegExp]> = [
      ["périmé", { exp: Math.floor(maintenant / 1000) - 1 }, /expir/],
      ["autre émetteur", { iss: "https://ailleurs.example" }, /émetteur/],
      ["autre client", { client_id: "une-autre-application" }, /autre application/],
      ["jeton d'identité", { token_use: "id" }, /usage/],
    ];

    for (const [nom, remplacement, attendu] of cas) {
      const jeton = await signer(privateKey, "k1", {
        ...chargeValide(maintenant),
        ...remplacement,
      });
      await assert.rejects(
        verifierJeton(jeton, COGNITO, {
          chercher: chercheurRendant(jwks),
          maintenant,
        }),
        (erreur: Error) => attendu.test(erreur.message),
        nom,
      );
    }
  });

  it("refuse une clé inconnue, un algorithme imposé et un jeton mal formé", async () => {
    const { privateKey, publicKey } = await paire();
    const maintenant = Date.now();
    const jwks = await jwksDe(publicKey, "k1");

    const inconnue = await signer(privateKey, "k-autre", chargeValide(maintenant));
    await assert.rejects(
      verifierJeton(inconnue, COGNITO, { chercher: chercheurRendant(jwks), maintenant }),
      /clé de signature inconnue/,
    );

    // « alg: none » est l'attaque classique : la refuser explicitement.
    const sansAlgo =
      `${enBase64Url(JSON.stringify({ alg: "none", kid: "k1" }))}.` +
      `${enBase64Url(JSON.stringify(chargeValide(maintenant)))}.`;
    await assert.rejects(
      verifierJeton(sansAlgo, COGNITO, { chercher: chercheurRendant(jwks), maintenant }),
      /algorithme refusé/,
    );

    await assert.rejects(
      verifierJeton("pas-un-jeton", COGNITO, { chercher: chercheurRendant(jwks) }),
      /mal formé/,
    );
  });

  it("ne redemande pas les clés publiques à chaque jeton", async () => {
    const { privateKey, publicKey } = await paire();
    const maintenant = Date.now();
    const jwks = await jwksDe(publicKey, "k1");
    let appels = 0;
    const chercher = (async () => {
      appels += 1;
      return { ok: true, status: 200, json: async () => jwks } as unknown as Response;
    }) as unknown as typeof fetch;

    const jeton = await signer(privateKey, "k1", chargeValide(maintenant));
    await verifierJeton(jeton, COGNITO, { chercher, maintenant });
    await verifierJeton(jeton, COGNITO, { chercher, maintenant });
    assert.equal(appels, 1);
  });
});

describe("adresses et en-tête", () => {
  it("construit l'adresse des clés et celle de l'émetteur", () => {
    assert.equal(
      adresseJwks(COGNITO),
      "https://cognito-idp.eu-west-3.amazonaws.com/eu-west-3_AbCdEf123/.well-known/jwks.json",
    );
    assert.equal(
      emetteur(COGNITO),
      "https://cognito-idp.eu-west-3.amazonaws.com/eu-west-3_AbCdEf123",
    );
  });

  it("lit le jeton de l'en-tête, et seulement en Bearer", () => {
    assert.equal(jetonDeLEntete("Bearer abc.def.ghi"), "abc.def.ghi");
    assert.equal(jetonDeLEntete("bearer abc.def.ghi"), "abc.def.ghi");
    assert.equal(jetonDeLEntete("Basic abc"), null);
    assert.equal(jetonDeLEntete("Bearer"), null);
    assert.equal(jetonDeLEntete(null), null);
  });
});
