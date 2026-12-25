/**
 * La configuration publique de la page, quand elle tourne sur AWS.
 *
 * En phase 2 (Cognito), la page a besoin de l'identifiant du pool, de celui
 * du client et de l'adresse du domaine heberge pour construire l'ecran de
 * connexion. Ces valeurs sont deposees par Terraform dans SSM Parameter
 * Store (`/foot-espagne/page-cognito-*`), pas dans le code ni dans un
 * fichier de configuration : un parametre se change sans reconstruire
 * l'image, et la page les relit a chaque chargement.
 *
 * Rien de secret ici : l'identifiant d'un client public et l'adresse du
 * domaine heberge sont visibles de tout navigateur qui se connecte. Le
 * client n'a pas de secret (`generate_secret = false`).
 *
 * En phase 1, les parametres n'existent pas encore : la route repond
 * `{ "cognito": null }` et la page reste ouverte.
 */

import { AwsClient } from "aws4fetch";
import { NextResponse } from "next/server";

// La configuration peut changer (bascule phase 2) : jamais de cache.
export const dynamic = "force-dynamic";

type Cognito = {
  region: string;
  poolId: string;
  clientId: string;
  domaine: string;
};

const prefixes = ["pool", "client", "domaine"] as const;

async function lireParametre(
  client: AwsClient,
  region: string,
  nom: string,
): Promise<string | null> {
  const reponse = await client.fetch(`https://ssm.${region}.amazonaws.com/`, {
    method: "POST",
    headers: {
      "content-type": "application/x-amz-json-1.1",
      "x-amz-target": "AmazonSSM.GetParameter",
    },
    body: JSON.stringify({ Name: nom, WithDecryption: false }),
  });
  if (!reponse.ok) {
    // ParameterNotFound en phase 1 : il n'y a simplement pas de Cognito.
    return null;
  }
  const corps = (await reponse.json()) as {
    Parameter?: { Value?: string };
  };
  const valeur = corps.Parameter?.Value;
  return typeof valeur === "string" && valeur.trim() ? valeur.trim() : null;
}

export const GET = async () => {
  const prefixe = (process.env.SSM_PREFIXE ?? "").trim().replace(/\/+$/, "");
  if (!prefixe) {
    return NextResponse.json({ cognito: null });
  }

  try {
    const region = process.env.AWS_REGION ?? "eu-west-3";
    const client = new AwsClient({
      accessKeyId: process.env.AWS_ACCESS_KEY_ID ?? "",
      secretAccessKey: process.env.AWS_SECRET_ACCESS_KEY ?? "",
      sessionToken: process.env.AWS_SESSION_TOKEN,
      service: "ssm",
      region,
    });
    const valeurs = await Promise.all(
      prefixes.map((suffixe) =>
        lireParametre(client, region, `${prefixe}/page-cognito-${suffixe}`),
      ),
    );
    const [poolId, clientId, domaine] = valeurs;
    if (!poolId || !clientId || !domaine) {
      return NextResponse.json({ cognito: null });
    }
    const cognito: Cognito = { region, poolId, clientId, domaine };
    return NextResponse.json({ cognito });
  } catch (erreur) {
    // Un incident SSM ne doit pas empecher d'afficher la page : sans
    // configuration, elle reste simplement en phase 1 (ouverte).
    console.error("lecture de la configuration SSM impossible", erreur);
    return NextResponse.json({ cognito: null });
  }
};
