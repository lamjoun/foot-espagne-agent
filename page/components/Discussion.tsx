"use client";

/**
 * La page de discussion.
 *
 * Elle lit les messages du fil : la question, la requête SQL envoyée par
 * l'agent, les lignes rendues par la base, puis la réponse rédigée. Tout ce
 * qu'il faut pour afficher la phrase, dessiner le graphique et montrer la
 * requête sur demande (écart E7 du brief).
 *
 * Le hook retenu est `useCopilotChatInternal`, qui donne le fil de la
 * discussion sans clé CopilotKit. Deux voisins ont été écartés :
 * `useCopilotChatHeadless_c` exige un abonnement « CopilotKit Intelligence »,
 * donc un fournisseur payant de plus ; et `useCopilotChat`, la variante
 * publique, ne renvoie plus les messages quand le fil est tenu par un agent
 * AG-UI — son `visibleMessages` reste vide, ce qui a été constaté ici.
 */

import { useCopilotChatInternal } from "@copilotkit/react-core";
import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";

import type { Moteur } from "@/app/page";

import { Graphique } from "@/components/Graphique";
import { formaterCompteur, libelleMoteur, lireEtat, type EtatPlafond } from "@/lib/etat";
import {
  construireSeries,
  lireTableau,
  lireTexte,
  texteRequetes,
  type Serie,
  type TypeGraphique,
} from "@/lib/reponse";

/** Un message au format AG-UI, réduit à ce que la page utilise. */
type MessageBrut = {
  id: string;
  role?: string;
  content?: string;
  toolCallId?: string;
  toolCalls?: {
    id?: string;
    function?: { name?: string; arguments?: string };
  }[];
};

type Tour = {
  id: string;
  question: string;
  texte: string;
  graphique: TypeGraphique | null;
  requetes: string[];
  series: Serie[];
};

const EXEMPLES = [
  "Qui sont les 3 meilleurs buteurs ?",
  "Quels sont les 4 premiers du classement ?",
  "Compare les points du Barça et du Real mois après mois",
  "Répartis les buts de la saison entre jeu, penalty et contre son camp",
];

const MOTEURS: { cle: Moteur; libelle: string; detail: string }[] = [
  { cle: "api", libelle: "API", detail: "DeepSeek, par appel direct" },
  { cle: "bedrock", libelle: "Bedrock", detail: "Claude, par AWS" },
];

/** L'en-tete d'authentification, ou rien du tout en phase 1 (page ouverte). */
function entetes(jeton: string | null): HeadersInit | undefined {
  return jeton ? { Authorization: `Bearer ${jeton}` } : undefined;
}

export function Discussion({
  moteur,
  choisirMoteur,
  recommencer,
  fil,
  jeton = null,
}: {
  moteur: Moteur;
  choisirMoteur: (moteur: Moteur) => void;
  recommencer: () => void;
  fil: number;
  jeton?: string | null;
}) {
  const { messages, sendMessage, isLoading } = useCopilotChatInternal();
  const [saisie, setSaisie] = useState("");
  const [panne, setPanne] = useState<string | null>(null);
  const [etat, setEtat] = useState<EtatPlafond | null>(null);
  const [annonce, setAnnonce] = useState(
    fil > 0 ? "Nouvelle discussion. Pose ta question." : "",
  );
  const bas = useRef<HTMLDivElement>(null);
  const saisieRef = useRef<HTMLInputElement>(null);

  const tours = useMemo(
    () => assembler(messages as unknown as MessageBrut[]),
    [messages],
  );

  /** Relit le compteur et le moteur SQL déclarés par le serveur. */
  const rafraichir = useCallback(async () => {
    try {
      const reponse = await fetch("/api/plafond", {
        cache: "no-store",
        headers: entetes(jeton),
      });
      if (!reponse.ok) return;
      const lu = lireEtat(await reponse.json());
      if (lu) setEtat(lu);
    } catch {
      // Le compteur est une commodité : son absence ne bloque pas la question.
    }
  }, [jeton]);

  useEffect(() => {
    void rafraichir();
  }, [rafraichir]);

  useEffect(() => {
    bas.current?.scrollIntoView({ behavior: "smooth" });
  }, [tours.length, isLoading]);

  /**
   * Quand l'agent est injoignable ou refuse la question, la bibliothèque
   * cliente écrit l'erreur dans la console et s'arrête là : `sendMessage` se
   * termine normalement et le provider ne prévient pas (son `onError` est
   * réservé aux clients munis d'une clé CopilotKit). La page resterait donc
   * muette, avec la question affichée et aucune réponse — le pire des cas
   * pour l'utilisateur.
   *
   * On s'en tient donc à ce qui est observable : un tour qui se termine sans
   * une ligne de réponse est une panne.
   */
  const dernier = tours[tours.length - 1];
  const travailEnCours = useRef(false);
  useEffect(() => {
    if (isLoading) {
      travailEnCours.current = true;
      return;
    }
    if (!travailEnCours.current) return;
    travailEnCours.current = false;
    if (dernier && !dernier.texte) {
      setPanne(PANNE);
    } else if (dernier) {
      // Annoncé une seule fois, à la fin : pas le flux mot à mot.
      setAnnonce(dernier.texte);
    }
    void rafraichir();
    // Le champ est désactivé pendant l'appel : le navigateur lui a retiré le
    // focus. On le lui rend, pour enchaîner ou corriger au clavier.
    saisieRef.current?.focus();
  }, [isLoading, dernier, rafraichir]);

  // Un modele declare hors service par la configuration : on dit pourquoi,
  // au lieu de laisser l'appel echouer sur un message de panne passagere.
  const raisonIndisponible = etat?.indisponibles?.[moteur] ?? null;

  async function envoyer(question: string) {
    if (!question.trim() || isLoading) return;

    if (raisonIndisponible) {
      // La question tapee reste dans le champ : rien n'a ete consomme.
      setPanne(raisonIndisponible);
      saisieRef.current?.focus();
      return;
    }

    // Le relais refuse la question au-delà du plafond, mais la bibliothèque
    // cliente avale ce refus sans rien dire : le fil resterait muet. On
    // demande donc l'état avant d'envoyer. La vraie barrière reste le
    // serveur ; ceci ne sert qu'à expliquer.
    const refus = await plafondAtteint(jeton);
    if (refus) {
      // La question tapée reste dans le champ : elle n'a pas été consommée.
      setPanne(refus);
      void rafraichir();
      saisieRef.current?.focus();
      return;
    }

    setSaisie("");
    setPanne(null);
    setAnnonce("");
    try {
      await sendMessage({
        id: crypto.randomUUID(),
        role: "user",
        content: question,
      } as never);
    } catch (erreur) {
      // Le détail part dans la console du navigateur et dans les journaux du
      // serveur ; l'utilisateur, lui, voit une phrase.
      console.error(erreur);
      setPanne(PANNE);
      void rafraichir();
    }
  }

  const moteurSql = etat?.moteur ?? libelleMoteur(undefined);

  return (
    <main className="page">
      <header>
        <div className="entete">
          <h1>Championnat d&apos;Espagne 2025-26</h1>
          <button
            type="button"
            className="recommencer"
            onClick={recommencer}
            disabled={isLoading}
            title="Efface la discussion et repart de zéro"
          >
            Recommencer
          </button>
        </div>
        <p className="sous-titre">
          Pose ta question en français. La réponse vient des données de la
          saison, pas de la mémoire du modèle.
        </p>

        <div className="reglages">
          <fieldset className="moteurs" disabled={isLoading}>
            <legend>Modèle</legend>
            {MOTEURS.map((choix) => {
              const horsService = etat?.indisponibles?.[choix.cle] ?? null;
              return (
                <label
                  key={choix.cle}
                  title={horsService ?? choix.detail}
                  className={horsService ? "moteur-hors-service" : undefined}
                >
                  <input
                    type="radio"
                    name="moteur"
                    value={choix.cle}
                    checked={moteur === choix.cle}
                    onChange={() => choisirMoteur(choix.cle)}
                  />
                  {choix.libelle}
                  <span className="moteur-detail">
                    {horsService ? "indisponible" : choix.detail}
                  </span>
                </label>
              );
            })}
          </fieldset>

          {etat && (
            <p
              className={etat.restantes === 0 ? "compteur epuise" : "compteur"}
            >
              {formaterCompteur(etat.restantes, etat.plafond)}
            </p>
          )}
        </div>

        {raisonIndisponible && (
          <p className="indisponible" role="status">
            {raisonIndisponible}
          </p>
        )}

        <p className="note">
          Recharger la page ou changer de modèle repart d&apos;une discussion
          vide ; une discussion laissée de côté 20 minutes est oubliée.
        </p>
      </header>

      <section className="fil" aria-label="Discussion">
        {tours.length === 0 && !isLoading && (
          <div className="exemples">
            <p>Par exemple :</p>
            {EXEMPLES.map((exemple) => (
              <button
                key={exemple}
                type="button"
                className="exemple"
                onClick={() => void envoyer(exemple)}
              >
                {exemple}
              </button>
            ))}
          </div>
        )}

        {tours.map((tour) => (
          <article key={tour.id} className="tour">
            <p className="question">{tour.question}</p>
            {tour.texte && <p className="reponse">{tour.texte}</p>}
            {tour.graphique && (
              <Graphique type={tour.graphique} series={tour.series} />
            )}
            {tour.requetes.length > 0 && (
              <Requetes requetes={tour.requetes} moteur={moteurSql} />
            )}
          </article>
        ))}

        {isLoading && (
          <p className="attente" role="status">
            Je consulte les données…
          </p>
        )}
        {panne && (
          <p className="panne" role="alert">
            {panne}
          </p>
        )}
        <p className="sr-only" role="status" aria-live="polite">
          {annonce}
        </p>
        <div ref={bas} />
      </section>

      <form
        className="saisie"
        onSubmit={(e) => {
          e.preventDefault();
          void envoyer(saisie);
        }}
      >
        <input
          ref={saisieRef}
          aria-label="Ta question"
          value={saisie}
          onChange={(e) => setSaisie(e.target.value)}
          placeholder="Combien de buts a marqué Mbappé ?"
          disabled={isLoading}
          autoFocus
        />
        <button type="submit" disabled={isLoading || !saisie.trim()}>
          Demander
        </button>
      </form>
    </main>
  );
}

const PANNE =
  "Je n'arrive pas à répondre pour le moment. Réessaie dans un instant.";

/**
 * Renvoie la phrase à afficher si le plafond du jour est atteint, sinon rien.
 * Le plafond n'est pas une panne : autant le nommer, sinon l'utilisateur
 * réessaie en vain.
 */
async function plafondAtteint(jeton: string | null): Promise<string | null> {
  try {
    const reponse = await fetch("/api/plafond", {
      cache: "no-store",
      headers: entetes(jeton),
    });
    if (!reponse.ok) return null;
    const verdict = await reponse.json();
    if (verdict?.autorise === false) {
      return (
        `Le nombre de questions pour aujourd'hui est atteint ` +
        `(${verdict.plafond}). Reviens demain.`
      );
    }
  } catch {
    // Route injoignable : on laisse l'envoi tenter sa chance.
  }
  return null;
}

/**
 * Écart E7 : la requête utilisée doit être consultable, copiable, et le
 * moteur qui l'a exécutée affiché. Le moteur vient du serveur (`/api/plafond`).
 */
function Requetes({
  requetes,
  moteur,
}: {
  requetes: string[];
  moteur: string;
}) {
  const [ouvert, setOuvert] = useState(false);
  const [copie, setCopie] = useState<"repos" | "copie" | "echec">("repos");
  const zone = useId();

  useEffect(() => {
    if (copie === "repos") return;
    const minuterie = setTimeout(() => setCopie("repos"), 2500);
    return () => clearTimeout(minuterie);
  }, [copie]);

  async function copier() {
    try {
      await navigator.clipboard.writeText(texteRequetes(requetes));
      setCopie("copie");
    } catch {
      setCopie("echec");
    }
  }

  return (
    <div className="sql">
      <div className="sql-barre">
        <button
          type="button"
          className="lien"
          aria-expanded={ouvert}
          aria-controls={zone}
          onClick={() => setOuvert(!ouvert)}
        >
          {ouvert ? "Masquer" : "Voir"} la requête SQL
          {requetes.length > 1 ? ` (${requetes.length})` : ""}
        </button>
        <span className="sql-moteur" title="Moteur de données interrogé">
          Moteur : {moteur}
        </span>
        {ouvert && (
          <button type="button" className="copier" onClick={() => void copier()}>
            {copie === "copie"
              ? "Copié"
              : copie === "echec"
                ? "Copie impossible"
                : "Copier"}
          </button>
        )}
      </div>
      <div id={zone} className="sql-detail" hidden={!ouvert}>
        {requetes.map((sql, i) => (
          <pre key={i}>
            <code>{sql}</code>
          </pre>
        ))}
      </div>
      <span className="sr-only" role="status">
        {copie === "copie"
          ? "Requête copiée dans le presse-papiers."
          : copie === "echec"
            ? "La copie automatique n'a pas fonctionné ; sélectionne la requête à la main."
            : ""}
      </span>
    </div>
  );
}

/**
 * Regroupe les messages en tours : une question, puis tout ce que l'agent a
 * fait pour y répondre.
 */
function assembler(messages: MessageBrut[]): Tour[] {
  const tours: Tour[] = [];
  let courant: Tour | null = null;

  for (const message of messages ?? []) {
    if (message.role === "user") {
      courant = {
        id: message.id,
        question: message.content ?? "",
        texte: "",
        graphique: null,
        requetes: [],
        series: [],
      };
      tours.push(courant);
      continue;
    }

    if (!courant) continue;

    // Les requêtes envoyées par l'agent.
    for (const appel of message.toolCalls ?? []) {
      if (appel.function?.name !== "executer_sql") continue;
      try {
        const parametres = JSON.parse(appel.function?.arguments ?? "{}");
        if (typeof parametres.sql === "string") {
          const sql = parametres.sql.replace(/\s+/g, " ").trim();
          if (!courant.requetes.includes(sql)) courant.requetes.push(sql);
        }
      } catch {
        // Arguments encore incomplets pendant le flux : on les reverra entiers.
      }
    }

    // Les lignes rendues par la base : elles alimentent le graphique.
    if (message.role === "tool") {
      const series = construireSeries(lireTableau(message.content));
      if (series.length > 0) courant.series = series;
      continue;
    }

    // La réponse rédigée.
    if (message.role === "assistant" && message.content) {
      const { texte, graphique } = lireTexte(message.content);
      if (texte) courant.texte = texte;
      if (graphique) courant.graphique = graphique;
    }
  }

  return tours;
}
