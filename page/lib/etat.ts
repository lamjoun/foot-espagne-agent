/**
 * Petits calculs d'affichage autour de l'état du service : le compteur de
 * questions restantes et le nom du moteur SQL interrogé.
 *
 * Fonctions pures, testées par `npm test`. Ce que la page affiche vient du
 * serveur : elle ne devine ni le plafond ni le moteur.
 */

export type EtatPlafond = {
  utilisees: number;
  plafond: number;
  restantes: number;
  moteur: string;
};

/**
 * Le nom lisible du moteur SQL, d'après la configuration du serveur.
 * Défaut : PostgreSQL, comme l'agent local.
 */
export function libelleMoteur(valeur: string | undefined | null): string {
  return (valeur ?? "").trim().toLowerCase() === "athena"
    ? "Athena"
    : "PostgreSQL";
}

/** Lit la réponse de /api/plafond ; rend null si elle est inexploitable. */
export function lireEtat(reponse: unknown): EtatPlafond | null {
  if (!reponse || typeof reponse !== "object") return null;
  const { utilisees, plafond, moteur } = reponse as Record<string, unknown>;
  if (
    typeof utilisees !== "number" ||
    !Number.isFinite(utilisees) ||
    utilisees < 0
  ) {
    return null;
  }
  if (typeof plafond !== "number" || !Number.isFinite(plafond) || plafond <= 0) {
    return null;
  }
  return {
    utilisees,
    plafond,
    restantes: Math.max(0, plafond - utilisees),
    moteur:
      typeof moteur === "string" && moteur.trim()
        ? moteur
        : libelleMoteur(null),
  };
}

/** La phrase du compteur, jamais négative. */
export function formaterCompteur(restantes: number, plafond: number): string {
  const n = Math.max(0, Math.floor(restantes));
  if (n === 0) {
    const unite = plafond > 1 ? "questions" : "question";
    return (
      `Le plafond de ${plafond} ${unite} par jour est atteint. ` +
      "Reviens demain."
    );
  }
  return n === 1
    ? `Il reste 1 question aujourd'hui (sur ${plafond}).`
    : `Il reste ${n} questions aujourd'hui (sur ${plafond}).`;
}
