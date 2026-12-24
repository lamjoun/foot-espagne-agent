import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Championnat d'Espagne 2025-26",
  description:
    "Pose une question en français sur la saison : un agent écrit la requête, la lance et répond.",
};

export default function RacineLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="fr">
      <body>{children}</body>
    </html>
  );
}