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
  /** Les modeles hors service, et pourquoi. Vide quand tout repond. */
  indisponibles: Record<string, string>;
};

/**
 * Les modeles hors service, declares par la configuration du deploiement.
 *
 * Forme : `cle:raison`, plusieurs separes par une barre verticale. Exemple :
 * `bedrock:L'acces aux modeles Bedrock n'est pas encore active sur ce compte.`
 *
 * Pourquoi une variable plutot qu'une detection : une panne de modele se
 * reconnait mal depuis une erreur de flux, et surtout l'utilisateur merite la
 * vraie raison - pas un � reessaie dans un instant � qui le fera attendre en
 * vain. Le jour ou Bedrock repond, on retire la variable, sans toucher au code.
 */
export function lireIndisponibles(
  valeur: string | undefined | null,
): Record<string, string> {
  const hors: Record<string, string> = {};
  for (const morceau of (valeur ?? "").split("|")) {
    const separateur = morceau.indexOf(":");
    if (separateur <= 0) continue;
    const cle = morceau.slice(0, separateur).trim();
    const raison = morceau.slice(separateur + 1).trim();
    if (cle && raison) hors[cle] = raison;
  }
  return hors;
}

/** Relit la carte des modeles hors service dans une reponse JSON. */
function lireCarte(valeur: unknown): Record<string, string> {
  if (!valeur || typeof valeur !== "object") return {};
  const carte: Record<string, string> = {};
  for (const [cle, raison] of Object.entries(valeur as Record<string, unknown>)) {
    if (typeof raison === "string" && raison.trim()) carte[cle] = raison;
  }
  return carte;
}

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
  const { utilisees, plafond, moteur, indisponibles } = reponse as Record<
    string,
    unknown
  >;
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
    indisponibles: lireCarte(indisponibles),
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
