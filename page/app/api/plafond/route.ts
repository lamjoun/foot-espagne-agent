/**
 * L'état du plafond de questions, pour que la page puisse dire pourquoi une
 * question a été refusée.
 *
 * Le relais vers l'agent répond en AG-UI : quand il refuse, la bibliothèque
 * cliente ne laisse remonter qu'un échec, sans le motif. La page vient donc
 * demander ici, et seulement en cas d'échec, s'il s'agit du plafond ou d'autre
 * chose. Cette route ne compte rien, elle ne fait que lire.
 */

import { NextResponse } from "next/server";

import { etat } from "@/lib/plafond";

export const GET = () => NextResponse.json(etat());
