/**
 * La configuration publique de la page, quand elle tourne sur AWS.
 *
 * En phase 2 (Cognito), la page a besoin de l'identifiant du pool, de celui
 * du client et de l'adresse du domaine hébergé pour construire l'écran de
 * connexion. Ces valeurs sont déposées par Terraform dans SSM Parameter
 * Store (`/foot-espagne/page-cognito-*`), pas dans le code ni dans un
 * fichier de configuration : un paramètre se change sans reconstruire
 * l'image, et la page les relit à chaque chargement.
 *
 * Rien de secret ici : l'identifiant d'un client public et l'adresse du
 * domaine hébergé sont visibles de tout navigateur qui se connecte. Le
 * client n'a pas de secret (`generate_secret = false`).
 *
 * En phase 1, les paramètres n'existent pas encore : la route répond
 * `{ "cognito": null }` et la page reste ouverte.
 *
 * La lecture elle-même est dans `lib/parametres.ts`, parce que le garde des
 * autres routes a besoin exactement des mêmes valeurs. Deux lectures
 * séparées finiraient par diverger, et la page afficherait un écran de
 * connexion que le serveur n'exigerait pas - ou l'inverse.
 */

import { NextResponse } from "next/server";

import { lireCognito } from "@/lib/parametres";

// La configuration peut changer (bascule phase 2) : jamais de cache HTTP.
export const dynamic = "force-dynamic";

export const GET = async () => {
  try {
    return NextResponse.json({ cognito: await lireCognito() });
  } catch (erreur) {
    // Un incident SSM ne doit pas empecher d'afficher la page : sans
    // configuration, elle reste simplement en phase 1 (ouverte).
    console.error("lecture de la configuration SSM impossible", erreur);
    return NextResponse.json({ cognito: null });
  }
};
