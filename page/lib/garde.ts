/**
 * Le garde commun aux routes : « y a-t-il un jeton valable ? ».
 *
 * Il est écrit une fois et appelé partout, parce qu'une route oubliée est
 * une porte ouverte. La règle est simple et vaut pour toutes : **si la
 * configuration Cognito existe, le jeton est obligatoire**. Il n'y a pas
 * de liste d'exceptions, et c'est voulu : une liste finit toujours par
 * contenir une ligne que personne ne sait plus justifier.
 *
 * En phase 1, `configCognito()` rend `null` et tout passe, exactement comme
 * avant. C'est le même code qui sert dans les deux phases, donc celui des
 * deux phases est éprouvé.
 */

// Chemin relatif, et non l'alias « @/ » : les tests tournent sous Node nu,
// qui ne connait pas les alias de Next.
import { jetonDeLEntete, verifierJeton, type Cognito } from "./jeton.ts";
import { lireCognito } from "./parametres.ts";

export type Verdict =
  | { ouvert: true }
  | { connecte: true; sujet: string }
  | { refus: string };

export async function controler(
  requete: Request,
  options: { cognito?: Cognito | null; chercher?: typeof fetch } = {},
): Promise<Verdict> {
  // La configuration vient de SSM, pas de l'environnement : la mettre dans
  // l'environnement de la Lambda creait un cycle Terraform (voir
  // lib/parametres.ts). Elle est lue une fois puis gardee en memoire.
  const cognito =
    options.cognito === undefined ? await lireCognito() : options.cognito;
  if (!cognito) return { ouvert: true };

  const jeton = jetonDeLEntete(requete.headers.get("authorization"));
  if (!jeton) return { refus: "Connexion requise." };

  try {
    const verifie = await verifierJeton(jeton, cognito, {
      chercher: options.chercher,
    });
    return { connecte: true, sujet: verifie.sujet };
  } catch (erreur) {
    // Le motif est utile pour comprendre, jamais pour contourner : il dit
    // ce qui cloche dans le jeton presente, rien sur ce qu'il faudrait.
    return { refus: erreur instanceof Error ? erreur.message : "Jeton refusé." };
  }
}

export function refuse(verdict: Verdict): string | null {
  return "refus" in verdict ? verdict.refus : null;
}
