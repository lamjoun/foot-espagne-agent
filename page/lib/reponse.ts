/**
 * Lecture d'un tour de discussion : la phrase, le graphique, la requête SQL.
 *
 * L'agent termine sa réponse par une ligne « GRAPHIQUE: ... », et la fait
 * précéder d'un marqueur « REPONSE: » quand il a posé ses idées avant de
 * rédiger. Les deux sont retirés avant affichage.
 *
 * Les données du graphique ne sont pas demandées au modèle : elles sont
 * reprises telles quelles du résultat de l'outil SQL. C'est plus sûr — le
 * modèle ne peut pas se tromper en recopiant — et cela ne coûte aucun jeton.
 */

export type TypeGraphique = "barres" | "courbes" | "camembert";

export type Serie = { nom: string; points: { x: string; y: number }[] };

export type TourLu = {
  texte: string;
  graphique: TypeGraphique | null;
  requetes: string[];
  series: Serie[];
};

const MARQUEUR = /R[EÉ]PONSE\s*:/gi;
const LIGNE_GRAPHIQUE = /^[ \t]*GRAPHIQUE[ \t]*:[ \t]*(\w+)[ \t]*$/im;

const TYPES: Record<string, TypeGraphique | null> = {
  barres: "barres",
  courbes: "courbes",
  camembert: "camembert",
  aucun: null,
};

/** Retire le brouillon et la ligne de graphique, rend la phrase et le type. */
export function lireTexte(brut: string): {
  texte: string;
  graphique: TypeGraphique | null;
} {
  let texte = brut ?? "";

  const marqueurs = [...texte.matchAll(MARQUEUR)];
  if (marqueurs.length > 0) {
    const dernier = marqueurs[marqueurs.length - 1];
    texte = texte.slice((dernier.index ?? 0) + dernier[0].length);
  }

  let graphique: TypeGraphique | null = null;
  const trouve = texte.match(LIGNE_GRAPHIQUE);
  if (trouve) {
    graphique = TYPES[trouve[1].toLowerCase()] ?? null;
    texte = texte.replace(LIGNE_GRAPHIQUE, "");
  }

  return { texte: texte.trim(), graphique };
}

type Tableau = { colonnes: string[]; lignes: string[][] };

/** Lit le résultat d'un appel à l'outil SQL, s'il en est un. */
export function lireTableau(contenu: unknown): Tableau | null {
  if (typeof contenu !== "string") return null;
  try {
    const objet = JSON.parse(contenu);
    if (Array.isArray(objet?.colonnes) && Array.isArray(objet?.lignes)) {
      return objet as Tableau;
    }
  } catch {
    // Ce n'était pas un résultat de requête : ce n'est pas une erreur.
  }
  return null;
}

const nombre = (valeur: string): number => {
  const propre = (valeur ?? "").replace(/[^\d,.-]/g, "").replace(",", ".");
  const n = Number.parseFloat(propre);
  return Number.isFinite(n) ? n : 0;
};

/**
 * Transforme un tableau SQL en séries traçables.
 *
 * Deux formes sont reconnues :
 *   2 colonnes (libellé, valeur)          -> une série
 *   3 colonnes (série, abscisse, valeur)  -> une série par valeur distincte
 *                                            de la première colonne
 */
export function construireSeries(tableau: Tableau | null): Serie[] {
  if (!tableau || tableau.lignes.length === 0) return [];
  const largeur = tableau.colonnes.length;

  if (largeur === 2) {
    return [
      {
        nom: tableau.colonnes[1],
        points: tableau.lignes.map((l) => ({ x: l[0], y: nombre(l[1]) })),
      },
    ];
  }

  if (largeur >= 3) {
    const par: Map<string, { x: string; y: number }[]> = new Map();
    for (const ligne of tableau.lignes) {
      const cle = ligne[0];
      if (!par.has(cle)) par.set(cle, []);
      par.get(cle)!.push({ x: abreger(ligne[1]), y: nombre(ligne[2]) });
    }
    return [...par.entries()].map(([nom, points]) => ({ nom, points }));
  }

  return [];
}

/** « 2025-08-01 00:00:00 » devient « août 2025 » : plus lisible sur un axe. */
function abreger(valeur: string): string {
  const date = valeur?.match(/^(\d{4})-(\d{2})/);
  if (!date) return valeur;
  const mois = [
    "janv.", "févr.", "mars", "avril", "mai", "juin",
    "juil.", "août", "sept.", "oct.", "nov.", "déc.",
  ];
  return `${mois[Number(date[2]) - 1]} ${date[1]}`;
}
