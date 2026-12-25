/**
 * Tests du compteur de questions, sans réseau ni bucket.
 *
 * Le magasin simulé reproduit le verrou optimiste de S3 : un ETag change à
 * chaque écriture, et une écriture avec un ETag périmé est refusée.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { compterDans, etatDans } from "./plafond.ts";
import type { EtatObjet, Magasin } from "./plafond.ts";

function magasinSimule(): Magasin & { ecritures: number } {
  let valeur: { n: number; etag: string } | null = null;
  let version = 0;
  return {
    ecritures: 0,
    async lire(): Promise<EtatObjet> {
      return valeur
        ? { utilisees: valeur.n, etag: valeur.etag }
        : { utilisees: 0, etag: null };
    },
    async ecrire(_cle, utilisees, etag) {
      // Conditionnel comme S3 : création seulement si absent, mise à jour
      // seulement si l'ETag lu est toujours le courant.
      const attendu = etag ?? null;
      const courant = valeur?.etag ?? null;
      if (attendu !== courant) return false;
      version += 1;
      valeur = { n: utilisees, etag: `"v${version}"` };
      this.ecritures += 1;
      return true;
    },
  };
}

describe("compteur de questions", () => {
  it("part de zero et compte chaque question une fois", async () => {
    const magasin = magasinSimule();
    const premier = await compterDans(magasin, "compteur/jour.json", 50);
    assert.deepEqual(premier, { autorise: true, utilisees: 1, plafond: 50 });
    const second = await compterDans(magasin, "compteur/jour.json", 50);
    assert.deepEqual(second, { autorise: true, utilisees: 2, plafond: 50 });
    assert.equal(magasin.ecritures, 2);
  });

  it("refuse au plafond sans ecrire, avec le message attendu", async () => {
    const magasin = magasinSimule();
    for (let i = 0; i < 2; i++) {
      await compterDans(magasin, "compteur/jour.json", 2);
    }
    const troisieme = await compterDans(magasin, "compteur/jour.json", 2);
    assert.equal(troisieme.autorise, false);
    assert.equal(troisieme.utilisees, 2);
    assert.equal(
      troisieme.message,
      "Le nombre de questions pour aujourd'hui est atteint (2). Reviens demain.",
    );
    assert.equal(magasin.ecritures, 2);
  });

  it("reprend sur la valeur fraiche apres un conflit 412", async () => {
    const magasin = magasinSimule();
    await compterDans(magasin, "compteur/jour.json", 50);

    // Une autre instance a lu 1 et ecrit 2 juste avant nous.
    const vraiLire = magasin.lire.bind(magasin);
    const vraiEcrire = magasin.ecrire.bind(magasin);
    let premierEssai = true;
    const enRetard: Magasin = {
      async lire(cle) {
        const etat = await vraiLire(cle);
        if (premierEssai) {
          premierEssai = false;
          await vraiEcrire(cle, etat.utilisees + 1, etat.etag);
          return etat; // valeur perimee : etag de v1 alors que v2 existe
        }
        return etat;
      },
      ecrire: vraiEcrire,
    };

    const verdict = await compterDans(enRetard, "compteur/jour.json", 50);
    // L'essai perime est refuse (412), la relecture voit 2 et ecrit 3.
    assert.deepEqual(verdict, { autorise: true, utilisees: 3, plafond: 50 });
    assert.equal(magasin.ecritures, 3);
  });

  it("n'accorde rien si chaque ecriture est en conflit", async () => {
    const toujoursEnConflit: Magasin = {
      async lire() {
        return { utilisees: 0, etag: '"v1"' };
      },
      async ecrire() {
        return false;
      },
    };
    const verdict = await compterDans(toujoursEnConflit, "compteur/jour.json", 50);
    assert.equal(verdict.autorise, false);
    assert.match(verdict.message ?? "", /très sollicité/);
  });

  it("etat lit sans ecrire et annonce le plafond atteint", async () => {
    const magasin = magasinSimule();
    const vide = await etatDans(magasin, "compteur/jour.json", 50);
    assert.deepEqual(vide, { autorise: true, utilisees: 0, plafond: 50 });
    assert.equal(magasin.ecritures, 0);

    for (let i = 0; i < 3; i++) {
      await compterDans(magasin, "compteur/jour.json", 3);
    }
    const plein = await etatDans(magasin, "compteur/jour.json", 3);
    assert.deepEqual(plein, { autorise: false, utilisees: 3, plafond: 3 });
    assert.equal(magasin.ecritures, 3);
  });
});
