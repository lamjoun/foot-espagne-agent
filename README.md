# foot-espagne-agent

Une page de discussion sur le championnat d'Espagne 2025-26. On pose une question en français, un agent IA écrit et lance la requête SQL, puis répond par une phrase, avec un graphique quand il faut comparer.

> **Qui sont les 3 meilleurs buteurs ?**
> Mbappé (25 buts), Muriqi (23) et Budimir (17), avec un graphique en barres.

## État

L'agent, la page, l'infrastructure Terraform et la chaîne de livraison GitHub Actions sont écrits et éprouvés en local. **Rien n'est encore déployé sur AWS** : l'application sera créée par le bouton « Créer et tester sur AWS », puis validée sur AgentCore, Athena et Bedrock.

## Architecture

```mermaid
flowchart LR
    U([Navigateur]) --> W[Page de discussion<br/>Next.js, CopilotKit<br/>AWS Lambda]
    C[Cognito] -.- W
    W <--> A[Agent<br/>Google ADK<br/>Bedrock AgentCore]
    A <--> M[Claude<br/>Amazon Bedrock]
    A -->|SQL, lecture seule| D[(Athena sur S3)]
```

## Arborescence

| Dossier | Contenu |
|---|---|
| `agent/` | l'agent et son outil SQL (Python) |
| `page/` | la page de discussion (TypeScript) |
| `donnees/` | la conversion du fichier source en 5 tables |
| `data/source/` | le fichier source de la saison |
| `tests/` | les tests ; `tests/oracle/cas.json` contient les 12 questions de référence et leurs réponses |
| `infra/bootstrap/`, `infra/demo/` | Terraform : le socle (état, registre, livraison, alerte de budget) et l'application |
| `scripts/` | contrôle des plans Terraform, inventaire AWS en lecture seule, vérification après déploiement |
| `.github/workflows/` | tests sans AWS et boutons « Créer et tester », « Supprimer », « Inventaire » |

## Données

`data/source/1-liga-full.txt` vient de [openfootball/espana](https://github.com/openfootball/espana) (saison 2025-26, commit `2a585f77`), en domaine public (CC0 1.0). Ces données sont tenues par des bénévoles et n'ont pas été comparées aux statistiques officielles.

## Licence

Aucune licence n'est encore choisie pour le code de ce dépôt.
