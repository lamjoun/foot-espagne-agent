/**
 * Les tests de la lecture d'un tour.
 *
 *     npm test
 *
 * Ils ne demandent ni serveur, ni réseau, ni base : uniquement des tableaux
 * de résultats tels que l'agent les renvoie. Chaque cas vient d'une question
 * réelle du jeu de référence, et plusieurs sont des défauts rencontrés —
 * notamment les trois meilleurs buteurs, qui donnaient une seule barre.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  construireSeries,
  lireTableau,
  lireTexte,
  texteRequetes,
} from "./reponse.ts";

describe("lireTexte", () => {
  it("coupe le brouillon laissé avant le marqueur", () => {
    const { texte } = lireTexte(
      "Let me query top scorers. Third is 17.\nREPONSE: Mbappé a marqué 25 buts.",
    );
    assert.equal(texte, "Mbappé a marqué 25 buts.");
  });

  it("garde le dernier marqueur quand le modèle en écrit deux", () => {
    const { texte } = lireTexte("REPONSE: brouillon\nREPONSE: la vraie phrase");
    assert.equal(texte, "la vraie phrase");
  });

  it("lit le type de graphique et retire la ligne", () => {
    const { texte, graphique } = lireTexte("Trois buteurs.\nGRAPHIQUE: barres");
    assert.equal(graphique, "barres");
    assert.equal(texte, "Trois buteurs.");
  });

  it("traite « aucun » comme pas de graphique", () => {
    assert.equal(lireTexte("Une seule valeur.\nGRAPHIQUE: aucun").graphique, null);
  });

  it("ignore un type inconnu plutôt que de planter", () => {
    assert.equal(lireTexte("Texte.\nGRAPHIQUE: nuage").graphique, null);
  });

  it("accepte une réponse sans marqueur ni graphique", () => {
    const { texte, graphique } = lireTexte("Le Barça est champion.");
    assert.equal(texte, "Le Barça est champion.");
    assert.equal(graphique, null);
  });
});

describe("lireTableau", () => {
  it("reconnaît un résultat de requête", () => {
    const lu = lireTableau('{"colonnes":["joueur","buts"],"lignes":[["Mbappé","25"]]}');
    assert.deepEqual(lu, { colonnes: ["joueur", "buts"], lignes: [["Mbappé", "25"]] });
  });

  it("rend null sur autre chose qu'un tableau", () => {
    assert.equal(lireTableau('{"refuse":"ecriture interdite"}'), null);
    assert.equal(lireTableau("pas du JSON"), null);
    assert.equal(lireTableau(undefined), null);
  });
});

describe("construireSeries", () => {
  it("trace une barre par joueur même quand le club est en colonne", () => {
    // Le défaut constaté : trois colonnes dont la première ne se répète pas.
    const series = construireSeries({
      colonnes: ["joueur", "club", "buts"],
      lignes: [
        ["Kylian MBAPPE", "Real Madrid C.F.", "25"],
        ["Vedat MURIQI", "RCD Mallorca", "23"],
        ["Ante BUDIMIR", "CA Osasuna", "17"],
      ],
    });
    assert.equal(series.length, 1);
    assert.deepEqual(
      series[0].points.map((p) => [p.x, p.y]),
      [["Kylian MBAPPE", 25], ["Vedat MURIQI", 23], ["Ante BUDIMIR", 17]],
    );
  });

  it("sépare les séries quand la première colonne se répète", () => {
    const series = construireSeries({
      colonnes: ["club", "mois", "points"],
      lignes: [
        ["Barcelona", "2025-08-01", "7"],
        ["Barcelona", "2025-09-01", "19"],
        ["Real Madrid C.F.", "2025-08-01", "9"],
        ["Real Madrid C.F.", "2025-09-01", "18"],
      ],
    });
    assert.deepEqual(series.map((s) => s.nom), ["Barcelona", "Real Madrid C.F."]);
    assert.deepEqual(series[0].points, [
      { x: "août 2025", y: 7 },
      { x: "sept. 2025", y: 19 },
    ]);
  });

  it("accepte une seule série qui se répète", () => {
    const series = construireSeries({
      colonnes: ["club", "mois", "points"],
      lignes: [
        ["Barcelona", "2025-08-01", "7"],
        ["Barcelona", "2025-09-01", "19"],
      ],
    });
    assert.equal(series.length, 1);
    assert.equal(series[0].nom, "Barcelona");
    assert.equal(series[0].points.length, 2);
  });

  it("lit la forme simple à deux colonnes", () => {
    const series = construireSeries({
      colonnes: ["type", "buts"],
      lignes: [["jeu", "896"], ["penalty", "104"], ["contre son camp", "24"]],
    });
    assert.equal(series.length, 1);
    assert.equal(series[0].nom, "buts");
    assert.deepEqual(series[0].points.map((p) => p.y), [896, 104, 24]);
  });

  it("prend toujours la dernière colonne comme valeur", () => {
    const series = construireSeries({
      colonnes: ["club", "joues", "gagnes", "points"],
      lignes: [["Barcelona", "38", "29", "94"], ["Real Madrid C.F.", "38", "26", "86"]],
    });
    assert.deepEqual(series[0].points.map((p) => p.y), [94, 86]);
  });

  it("rend une liste vide plutôt que de planter", () => {
    assert.deepEqual(construireSeries(null), []);
    assert.deepEqual(construireSeries({ colonnes: ["buts"], lignes: [["25"]] }), []);
    assert.deepEqual(construireSeries({ colonnes: ["a", "b"], lignes: [] }), []);
  });

  it("met zéro quand la valeur n'est pas un nombre", () => {
    const series = construireSeries({
      colonnes: ["club", "points"],
      lignes: [["Barcelona", "inconnu"]],
    });
    assert.equal(series[0].points[0].y, 0);
  });
});

describe("texteRequetes", () => {
  it("termine la requête par un point-virgule", () => {
    assert.equal(texteRequetes(["SELECT 1"]), "SELECT 1;");
  });

  it("ne double pas le point-virgule déjà présent", () => {
    assert.equal(texteRequetes(["SELECT 1;"]), "SELECT 1;");
  });

  it("sépare plusieurs requêtes par une ligne vide", () => {
    assert.equal(
      texteRequetes(["SELECT 1", "SELECT 2;"]),
      "SELECT 1;\n\nSELECT 2;",
    );
  });

  it("ignore les entrées vides", () => {
    assert.equal(texteRequetes(["", "  "]), "");
  });
});
