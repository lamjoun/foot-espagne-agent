# Image de l'agent : conteneur ARM64 ecoute sur 8080, pour AgentCore Runtime.
#
# Construite depuis la racine du depot :
#   docker buildx build --platform linux/arm64 --provenance=false -f Dockerfile -t <image> .
#
# Le conteneur interroge Athena (MOTEUR=athena, fourni par Terraform) ; il
# n'embarque ni psycopg ni les donnees. La cle LLM et le modele sont lus au
# demarrage dans SSM Parameter Store (SSM_PREFIXE=/foot-espagne), jamais
# copies dans l'image ni dans l'etat Terraform.

FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    AGENT_HOTE=0.0.0.0 \
    AGENT_PORT=8080

WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY agent ./agent

EXPOSE 8080
CMD ["python", "agent/serveur.py"]
