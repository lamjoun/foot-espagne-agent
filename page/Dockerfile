# Image de la page : Next.js en sortie autonome, derriere le Lambda Web Adapter.
#
# Construite depuis le dossier page/ :
#   docker buildx build --platform linux/arm64 --provenance=false -f Dockerfile -t <image> .
#
# Le Lambda Web Adapter est un binaire precompile (multi-arch, dont arm64)
# copie comme extension Lambda : il fait ecouter l'application sur le port
# 8080 et relaie les requetes de l'URL de fonction jusqu'au serveur Next.

FROM node:22-bookworm-slim AS construction

WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .
RUN npm run build


FROM node:22-bookworm-slim AS execution

WORKDIR /app
ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=8080 \
    HOSTNAME=0.0.0.0 \
    AWS_LWA_PORT=8080

# La sortie autonome contient deja node_modules et server.js. Les fichiers
# statiques ne sont pas inclus dans standalone : on les copie a cote.
COPY --from=construction /app/.next/standalone ./
COPY --from=construction /app/.next/static ./.next/static

COPY --from=public.ecr.aws/awsguru/aws-lambda-adapter:1.1.0 /lambda-adapter /opt/extensions/lambda-adapter

EXPOSE 8080
CMD ["node", "server.js"]
