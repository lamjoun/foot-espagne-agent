/**
 * Tests du garde commun aux routes.
 *
 * Le plus important est le premier : **en phase 1 rien ne change**. C'est
 * ce qui permet de livrer ce code avant d'activer Cognito, et c'est aussi
 * ce qui se casserait le plus discrètement — une page soudain fermée alors
 * qu'aucun compte n'existe encore.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { controler, refuse } from "./garde.ts";
import { lireCognito, oublierLaConfig } from "./parametres.ts";

function requete(entete?: string): Request {
  return new Request("https://exemple/api/plafond", {
    headers: entete ? { authorization: entete } : undefined,
  });
}

describe("lireCognito", () => {
  it("ne voit rien sans prefixe SSM : c'est la phase 1", async () => {
    oublierLaConfig();
    assert.equal(await lireCognito({ env: {} }), null);
  });
});

describe("controler", () => {
  it("laisse tout passer en phase 1, même sans en-tête", async () => {
    const verdict = await controler(requete(), { cognito: null });
    assert.deepEqual(verdict, { ouvert: true });
    assert.equal(refuse(verdict), null);
  });

  it("refuse l'absence de jeton dès que Cognito est configuré", async () => {
    const verdict = await controler(requete(), {
      cognito: { region: "eu-west-3", poolId: "p", clientId: "c" },
    });
    assert.match(refuse(verdict) ?? "", /Connexion requise/);
  });

  it("refuse un jeton illisible sans laisser filtrer d'exception", async () => {
    const verdict = await controler(requete("Bearer n-importe-quoi"), {
      cognito: { region: "eu-west-3", poolId: "p", clientId: "c" },
      chercher: (async () => {
        throw new Error("le reseau ne doit meme pas etre sollicite");
      }) as unknown as typeof fetch,
    });
    // Un jeton mal formé est rejeté avant tout appel réseau.
    assert.match(refuse(verdict) ?? "", /mal formé/);
  });
});
