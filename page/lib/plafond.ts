/**
 * Le plafond de questions par jour.
 *
 * Hypothèse Q4 du brief : 50 questions par jour. Le but n'est pas de limiter
 * l'usage, c'est d'éviter qu'une boucle ou une curiosité fasse grimper la
 * facture sans qu'on s'en aperçoive.
 *
 * Ici le compteur vit en mémoire, ce qui suffit en local. Sur AWS il faudra
 * une petite table DynamoDB (hypothèse Q5) : une ligne par jour. Seule
 * l'implémentation de `compter` change ; l'appelant, lui, ne bouge pas.
 */

const PLAFOND = Number(process.env.PLAFOND_QUESTIONS_PAR_JOUR ?? 50);

/** Le jour courant, en heure de Paris : la facturation AWS suit l'UTC, mais
 *  l'utilisateur raisonne en jours locaux. */
function jour(): string {
  return new Date().toLocaleDateString("fr-CA", { timeZone: "Europe/Paris" });
}

const compteurs = new Map<string, number>();

export type Verdict = {
  autorise: boolean;
  utilisees: number;
  plafond: number;
  message?: string;
};

/** Compte une question et dit si elle est permise. */
export function compter(): Verdict {
  const cle = jour();
  const utilisees = compteurs.get(cle) ?? 0;

  if (utilisees >= PLAFOND) {
    return {
      autorise: false,
      utilisees,
      plafond: PLAFOND,
      message:
        `Le nombre de questions pour aujourd'hui est atteint ` +
        `(${PLAFOND}). Reviens demain.`,
    };
  }

  compteurs.set(cle, utilisees + 1);

  // Les jours passés ne servent plus à rien.
  for (const autre of compteurs.keys()) {
    if (autre !== cle) compteurs.delete(autre);
  }

  return { autorise: true, utilisees: utilisees + 1, plafond: PLAFOND };
}

export function etat(): Verdict {
  const utilisees = compteurs.get(jour()) ?? 0;
  return { autorise: utilisees < PLAFOND, utilisees, plafond: PLAFOND };
}
