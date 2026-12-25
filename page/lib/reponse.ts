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
 * La valeur est toujours la dernière colonne. Ce qui précède décrit la ligne.
 *
 * Reste à savoir si la première colonne nomme une série ou un libellé. On ne
 * peut pas en juger sur le nombre de colonnes : « joueur, club, buts » et
 * « club, mois, points » en ont trois, et ne se tracent pas du tout pareil.
 * Le critère est donc **la répétition** : une colonne qui nomme des séries se
 * répète forcément, puisqu'une série a plusieurs points. Une colonne dont
 * toutes les valeurs sont distinctes est un libellé.
 *
 * C'est ce qui manquait : « les 3 meilleurs buteurs » renvoyait joueur, club
 * et buts, et donnait trois séries d'un point — soit une seule barre à
 * l'écran, étiquetée avec la fin du nom du club.
 */
export function construireSeries(tableau: Tableau | null): Serie[] {
  if (!tableau || tableau.lignes.length === 0) return [];
  const largeur = tableau.colonnes.length;
  if (largeur < 2) return [];

  const valeur = largeur - 1;

  if (largeur >= 3) {
    const distinctes = new Set(tableau.lignes.map((l) => l[0])).size;
    if (distinctes < tableau.lignes.length) {
      const par = new Map<string, { x: string; y: number }[]>();
      for (const ligne of tableau.lignes) {
        const cle = ligne[0];
        if (!par.has(cle)) par.set(cle, []);
        par.get(cle)!.push({ x: abreger(ligne[1]), y: nombre(ligne[valeur]) });
      }
      return [...par.entries()].map(([nom, points]) => ({ nom, points }));
    }
  }

  return [
    {
      nom: tableau.colonnes[valeur],
      points: tableau.lignes.map((l) => ({
        x: abreger(l[0]),
        y: nombre(l[valeur]),
      })),
    },
  ];
}

/**
 * Le texte copié par le bouton « Copier » : toutes les requêtes d'un tour,
 * séparées par une ligne vide, chacune terminée par un point-virgule.
 */
export function texteRequetes(requetes: string[]): string {
  return requetes
    .map((requete) => requete.trim())
    .filter(Boolean)
    .map((requete) => (requete.endsWith(";") ? requete : `${requete};`))
    .join("\n\n");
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
