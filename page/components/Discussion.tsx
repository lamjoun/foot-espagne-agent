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
import { useEffect, useMemo, useRef, useState } from "react";

import type { Moteur } from "@/app/page";

import { Graphique } from "@/components/Graphique";
import {
  construireSeries,
  lireTableau,
  lireTexte,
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

export function Discussion({
  moteur,
  choisirMoteur,
}: {
  moteur: Moteur;
  choisirMoteur: (moteur: Moteur) => void;
}) {
  const { messages, sendMessage, isLoading } = useCopilotChatInternal();
  const [saisie, setSaisie] = useState("");
  const [panne, setPanne] = useState<string | null>(null);
  const bas = useRef<HTMLDivElement>(null);

  const tours = useMemo(
    () => assembler(messages as unknown as MessageBrut[]),
    [messages],
  );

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
    if (dernier && !dernier.texte) setPanne(PANNE);
  }, [isLoading, dernier]);

  async function envoyer(question: string) {
    if (!question.trim() || isLoading) return;
    setSaisie("");
    setPanne(null);

    // Le relais refuse la question au-delà du plafond, mais la bibliothèque
    // cliente avale ce refus sans rien dire : le fil resterait muet. On
    // demande donc l'état avant d'envoyer. La vraie barrière reste le
    // serveur ; ceci ne sert qu'à expliquer.
    const refus = await plafondAtteint();
    if (refus) {
      setPanne(refus);
      return;
    }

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
    }
  }

  return (
    <main className="page">
      <header>
        <h1>Championnat d&apos;Espagne 2025-26</h1>
        <p className="sous-titre">
          Pose ta question en français. La réponse vient des données de la
          saison, pas de la mémoire du modèle.
        </p>

        <fieldset className="moteurs" disabled={isLoading}>
          <legend>Modèle</legend>
          {MOTEURS.map((choix) => (
            <label key={choix.cle} title={choix.detail}>
              <input
                type="radio"
                name="moteur"
                value={choix.cle}
                checked={moteur === choix.cle}
                onChange={() => choisirMoteur(choix.cle)}
              />
              {choix.libelle}
            </label>
          ))}
        </fieldset>
      </header>

      <section className="fil">
        {tours.length === 0 && !isLoading && (
          <div className="exemples">
            <p>Par exemple :</p>
            {EXEMPLES.map((exemple) => (
              <button
                key={exemple}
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
            {tour.requetes.length > 0 && <Requetes requetes={tour.requetes} />}
          </article>
        ))}

        {isLoading && <p className="attente">Je consulte les données…</p>}
        {panne && <p className="panne">{panne}</p>}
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
async function plafondAtteint(): Promise<string | null> {
  try {
    const reponse = await fetch("/api/plafond");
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

/** Écart E7 : la requête utilisée doit être consultable. */
function Requetes({ requetes }: { requetes: string[] }) {
  const [ouvert, setOuvert] = useState(false);
  return (
    <div className="sql">
      <button className="lien" onClick={() => setOuvert(!ouvert)}>
        {ouvert ? "Masquer" : "Voir"} la requête SQL
        {requetes.length > 1 ? ` (${requetes.length})` : ""}
      </button>
      {ouvert &&
        requetes.map((sql, i) => (
          <pre key={i}>
            <code>{sql}</code>
          </pre>
        ))}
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
