import type { NextConfig } from "next";

const config: NextConfig = {
  // La page tourne dans Lambda derriere le Lambda Web Adapter : la sortie
  // autonome evite d'embarquer tout node_modules dans l'image.
  output: "standalone",
  reactStrictMode: true,
};

export default config;