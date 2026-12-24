"use client";

/**
 * Le graphique qui accompagne une réponse.
 *
 * Le type vient de l'agent, les données du résultat SQL. Rien n'est inventé
 * ici : si les séries sont vides, on n'affiche pas de graphique plutôt que
 * d'en dessiner un faux.
 */

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { Serie, TypeGraphique } from "@/lib/reponse";

const COULEURS = [
  "#2563eb", "#dc2626", "#16a34a", "#ca8a04",
  "#9333ea", "#0891b2", "#ea580c", "#4b5563",
];

export function Graphique({
  type,
  series,
}: {
  type: TypeGraphique;
  series: Serie[];
}) {
  if (series.length === 0 || series.every((s) => s.points.length === 0)) {
    return null;
  }

  return (
    <div className="graphique">
      <ResponsiveContainer width="100%" height={260}>
        {type === "camembert" ? (
          <PieChart>
            <Pie
              data={series[0].points.map((p) => ({ name: p.x, value: p.y }))}
              dataKey="value"
              nameKey="name"
              cy="45%"
              outerRadius={78}
              // Seule la valeur est écrite sur le secteur : les libellés
              // partent dans la légende, où ils ne débordent pas.
              label={(p: { value?: number }) => `${p.value}`}
              labelLine={false}
            >
              {series[0].points.map((_, i) => (
                <Cell key={i} fill={COULEURS[i % COULEURS.length]} />
              ))}
            </Pie>
            <Tooltip />
            <Legend verticalAlign="bottom" />
          </PieChart>
        ) : type === "courbes" ? (
          <LineChart data={fusionner(series)}>
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis dataKey="x" tick={{ fontSize: 12 }} />
            <YAxis tick={{ fontSize: 12 }} />
            <Tooltip />
            <Legend />
            {series.map((s, i) => (
              <Line
                key={s.nom}
                type="monotone"
                dataKey={s.nom}
                stroke={COULEURS[i % COULEURS.length]}
                strokeWidth={2}
                dot={false}
              />
            ))}
          </LineChart>
        ) : (
          <BarChart
            data={series[0].points}
            margin={{ top: 8, right: 8, left: 0, bottom: 44 }}
          >
            <CartesianGrid strokeDasharray="3 3" stroke="#e5e7eb" />
            <XAxis
              dataKey="x"
              tick={{ fontSize: 11 }}
              interval={0}
              angle={-30}
              textAnchor="end"
              height={56}
              // Les noms de joueurs sont longs : on garde le nom de famille,
              // qui est celui que l'utilisateur lit.
              tickFormatter={abregerLibelle}
            />
            <YAxis tick={{ fontSize: 12 }} />
            <Tooltip />
            <Bar dataKey="y" name={series[0].nom}>
              {series[0].points.map((_, i) => (
                <Cell key={i} fill={COULEURS[i % COULEURS.length]} />
              ))}
            </Bar>
          </BarChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}

/**
 * Raccourcit un libellé d'axe sans le rendre méconnaissable : « Kylian MBAPPE »
 * devient « MBAPPE », « Real Madrid C.F. » reste entier.
 */
function abregerLibelle(valeur: string): string {
  // Ce qui est entre parenthèses est une précision, pas le nom : « Kylian
  // Mbappé (Real Madrid C.F.) » doit donner « Mbappé », jamais « C.F. ».
  const texte = String(valeur ?? "")
    .replace(/\s*\([^)]*\)\s*/g, " ")
    .trim();
  if (texte.length <= 14) return texte;
  const mots = texte.split(/\s+/);
  const dernier = mots[mots.length - 1];
  if (mots.length > 1 && dernier.length >= 4) return dernier;
  return texte.slice(0, 13) + "…";
}

/** Plusieurs séries sur un même axe : une ligne par abscisse. */
function fusionner(series: Serie[]): Record<string, string | number>[] {
  const abscisses: string[] = [];
  for (const serie of series) {
    for (const point of serie.points) {
      if (!abscisses.includes(point.x)) abscisses.push(point.x);
    }
  }

  return abscisses.map((x) => {
    const ligne: Record<string, string | number> = { x };
    for (const serie of series) {
      const point = serie.points.find((p) => p.x === x);
      if (point) ligne[serie.nom] = point.y;
    }
    return ligne;
  });
}
