"use client";

/**
 * L'enveloppe qui décide si la page est ouverte ou s'il faut se connecter.
 *
 * Elle interroge `/api/config` : tant que Cognito n'est pas déployé, la
 * route répond `{ cognito: null }` et la page reste exactement ce qu'elle
 * était en phase 1. C'est ce qui permet de livrer ce code **avant**
 * d'activer Cognito, puis de basculer par une simple variable Terraform,
 * sans reconstruire l'image.
 *
 * Elle ne décore rien tant qu'elle ne sait pas : afficher « connecte-toi »
 * puis se raviser une seconde plus tard serait pire que d'attendre.
 */

import { useCallback, useEffect, useState } from "react";

import {
  adresseConnexion,
  adresseDeconnexion,
  echangerLeCode,
  ecrireSession,
  lireSession,
  renouveler,
  valide,
  type Cognito,
  type Session,
} from "@/lib/cognito";

type Etat =
  | { phase: "attente" }
  | { phase: "ouverte" }
  | { phase: "a-connecter"; cognito: Cognito; motif?: string }
  | { phase: "connectee"; cognito: Cognito; session: Session };

export function Connexion({
  enfants,
}: {
  enfants: (jeton: string | null) => React.ReactNode;
}) {
  const [etat, setEtat] = useState<Etat>({ phase: "attente" });

  useEffect(() => {
    let vivant = true;

    (async () => {
      let cognito: Cognito | null = null;
      try {
        const reponse = await fetch("/api/config", { cache: "no-store" });
        cognito = ((await reponse.json()) as { cognito: Cognito | null }).cognito;
      } catch {
        cognito = null;
      }
      if (!vivant) return;
      if (!cognito) {
        setEtat({ phase: "ouverte" });
        return;
      }

      // Retour de l'écran Cognito : un code dans l'adresse.
      const parametres = new URLSearchParams(window.location.search);
      const code = parametres.get("code");
      if (code) {
        try {
          const session = await echangerLeCode(
            cognito,
            code,
            parametres.get("state"),
          );
          ecrireSession(session);
          // Nettoyer l'adresse : laisser le code visible inviterait à le
          // recharger, et un code ne sert qu'une fois.
          window.history.replaceState({}, "", window.location.pathname);
          if (vivant) setEtat({ phase: "connectee", cognito, session });
          return;
        } catch (erreur) {
          window.history.replaceState({}, "", window.location.pathname);
          if (vivant) {
            setEtat({
              phase: "a-connecter",
              cognito,
              motif: erreur instanceof Error ? erreur.message : undefined,
            });
          }
          return;
        }
      }

      let session = lireSession();
      if (session && !valide(session)) {
        session = await renouveler(cognito, session);
        ecrireSession(session);
      }
      if (!vivant) return;
      setEtat(
        session && valide(session)
          ? { phase: "connectee", cognito, session }
          : { phase: "a-connecter", cognito },
      );
    })();

    return () => {
      vivant = false;
    };
  }, []);

  const seConnecter = useCallback(async () => {
    if (etat.phase !== "a-connecter") return;
    window.location.href = await adresseConnexion(etat.cognito);
  }, [etat]);

  const seDeconnecter = useCallback(() => {
    if (etat.phase !== "connectee") return;
    ecrireSession(null);
    window.location.href = adresseDeconnexion(etat.cognito);
  }, [etat]);

  if (etat.phase === "attente") {
    return <p className="attente">Chargement…</p>;
  }

  if (etat.phase === "ouverte") {
    return <>{enfants(null)}</>;
  }

  if (etat.phase === "a-connecter") {
    return (
      <main className="connexion">
        <h1>Championnat d&apos;Espagne 2025-26</h1>
        <p>
          Cette page demande une connexion. Les comptes sont créés par
          l&apos;administrateur : l&apos;inscription libre est fermée, pour
          que le plafond de questions ne soit pas partagé avec des inconnus.
        </p>
        {etat.motif ? <p role="alert">{etat.motif}</p> : null}
        <button type="button" onClick={seConnecter}>
          Se connecter
        </button>
      </main>
    );
  }

  return (
    <>
      <div className="barre-session">
        <button type="button" onClick={seDeconnecter}>
          Se déconnecter
        </button>
      </div>
      {enfants(etat.session.jeton)}
    </>
  );
}
