/**
 * Les tests du compteur de questions et du nom du moteur SQL.
 *
 *     npm test
 *
 * Fonctions pures : ni serveur, ni réseau.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  formaterCompteur,
  libelleMoteur,
  lireEtat,
  lireIndisponibles,
} from "./etat.ts";

describe("lireIndisponibles", () => {
  it("lit une liste cle:raison separee par des barres", () => {
    assert.deepEqual(
      lireIndisponibles("bedrock:Acces non active|autre:En panne"),
      { bedrock: "Acces non active", autre: "En panne" },
    );
  });

  it("garde la raison entiere, deux-points compris", () => {
    assert.deepEqual(lireIndisponibles("bedrock:Erreur 002 : refus du compte"), {
      bedrock: "Erreur 002 : refus du compte",
    });
  });

  it("ignore le vide et les morceaux incomplets", () => {
    assert.deepEqual(lireIndisponibles(undefined), {});
    assert.deepEqual(lireIndisponibles(""), {});
    assert.deepEqual(lireIndisponibles("bedrock|:raison|bedrock:  "), {});
  });
});

describe("libelleMoteur", () => {
  it("nomme Athena quand le serveur l'indique", () => {
    assert.equal(libelleMoteur("athena"), "Athena");
    assert.equal(libelleMoteur(" ATHENA "), "Athena");
  });

  it("nomme PostgreSQL par défaut ou pour postgresql", () => {
    assert.equal(libelleMoteur("postgresql"), "PostgreSQL");
    assert.equal(libelleMoteur(undefined), "PostgreSQL");
    assert.equal(libelleMoteur(""), "PostgreSQL");
  });
});

describe("lireEtat", () => {
  it("lit la réponse de /api/plafond et calcule les questions restantes", () => {
    assert.deepEqual(
      lireEtat({ autorise: true, utilisees: 12, plafond: 50, moteur: "Athena" }),
      {
        utilisees: 12,
        plafond: 50,
        restantes: 38,
        moteur: "Athena",
        indisponibles: {},
      },
    );
  });

  it("rapporte les modeles hors service annonces par le serveur", () => {
    const etat = lireEtat({
      utilisees: 0,
      plafond: 50,
      moteur: "Athena",
      indisponibles: { bedrock: "Acces pas encore active.", vide: "  " },
    });
    assert.deepEqual(etat?.indisponibles, {
      bedrock: "Acces pas encore active.",
    });
  });

  it("ne descend pas sous zéro", () => {
    const etat = lireEtat({ utilisees: 60, plafond: 50, moteur: "PostgreSQL" });
    assert.equal(etat?.restantes, 0);
  });

  it("rend null sur une réponse inexploitable", () => {
    assert.equal(lireEtat(null), null);
    assert.equal(lireEtat("erreur"), null);
    assert.equal(lireEtat({ plafond: 50 }), null);
    assert.equal(lireEtat({ utilisees: 1, plafond: 0, moteur: "Athena" }), null);
  });

  it("retombe sur PostgreSQL si le moteur manque", () => {
    assert.equal(lireEtat({ utilisees: 0, plafond: 50 })?.moteur, "PostgreSQL");
  });
});

describe("formaterCompteur", () => {
  it("accorde le singulier", () => {
    assert.equal(
      formaterCompteur(1, 50),
      "Il reste 1 question aujourd'hui (sur 50).",
    );
  });

  it("écrit le pluriel", () => {
    assert.equal(
      formaterCompteur(50, 50),
      "Il reste 50 questions aujourd'hui (sur 50).",
    );
  });

  it("annonce le plafond atteint sans nombre négatif", () => {
    const attendu =
      "Le plafond de 50 questions par jour est atteint. Reviens demain.";
    assert.equal(formaterCompteur(0, 50), attendu);
    assert.equal(formaterCompteur(-3, 50), attendu);
  });

  it("accorde le plafond au singulier", () => {
    assert.equal(
      formaterCompteur(0, 1),
      "Le plafond de 1 question par jour est atteint. Reviens demain.",
    );
  });
});
