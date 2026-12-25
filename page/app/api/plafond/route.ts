/**
 * L'état du plafond de questions, pour que la page puisse dire pourquoi une
 * question a été refusée et afficher ce qu'il reste aujourd'hui.
 *
 * Le relais vers l'agent répond en AG-UI : quand il refuse, la bibliothèque
 * cliente ne laisse remonter qu'un échec, sans le motif. La page vient donc
 * demander ici, et seulement en cas d'échec, s'il s'agit du plafond ou d'autre
 * chose. Cette route ne compte rien, elle ne fait que lire.
 *
 * Elle porte aussi le nom du moteur SQL : l'agent est le seul à savoir
 * vraiment lequel il interroge, mais la page affiche le moteur configuré pour
 * ce déploiement (`MOTEUR`, la même variable que côté agent).
 */

import { NextResponse } from "next/server";

import { controler, refuse } from "@/lib/garde";
import { libelleMoteur, lireIndisponibles } from "@/lib/etat";
import { etat } from "@/lib/plafond";

// L'état change à chaque question : jamais de réponse mise en cache.
export const dynamic = "force-dynamic";

export const GET = async (requete: Request) => {
  // Même cette lecture est protégée en phase 2 : le compteur dit combien de
  // questions ont été posées aujourd'hui, ce qui ne regarde pas un inconnu.
  const motif = refuse(await controler(requete));
  if (motif) return NextResponse.json({ erreur: motif }, { status: 401 });

  return NextResponse.json({
    ...(await etat()),
    moteur: libelleMoteur(process.env.MOTEUR),
    // Les modeles qu'on sait hors service, avec leur raison : la page le dit
    // plutot que de laisser croire a une panne passagere.
    indisponibles: lireIndisponibles(process.env.MODELES_INDISPONIBLES),
  });
};
