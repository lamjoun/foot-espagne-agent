# foot-espagne-agent

Une page de discussion sur le championnat d'Espagne 2025-26. On pose une question en français, un agent IA écrit et lance la requête SQL, puis répond par une phrase, avec un graphique quand il faut comparer.

> **Qui sont les 3 meilleurs buteurs ?**
> Mbappé (25 buts), Muriqi (23) et Budimir (17), avec un graphique en barres.

## État

L'agent, la page, l'infrastructure Terraform et la chaîne de livraison GitHub Actions sont écrits, éprouvés en local, et **déployés sur AWS** : la page tourne sur Lambda, l'agent sur AgentCore, les données sont interrogées par Athena. Reste à valider avec Claude sur Bedrock, dont l'accès n'est pas encore ouvert sur le compte ; en attendant, l'application appelle le modèle par une API directe, et la page le dit.

## Deux pages, deux rôles

Le déploiement et le métier ne se mélangent jamais :

| | Ce qu'elle fait | Où elle tourne |
|---|---|---|
| **La page de discussion** (`page/`) | poser des questions, afficher réponses et graphiques. Elle ne crée rien, ne détruit rien, et ignore tout du déploiement | déployée sur AWS Lambda |
| **La page d'exploitation** (`exploitation/`) | créer l'infrastructure, déployer, montrer l'état et le coût, tout supprimer | sur le poste, en Streamlit, **jamais déployée** |

Un bouton « tout supprimer » n'a rien à faire à côté d'un écran d'utilisateur : les droits n'ont rien de commun, et l'application doit pouvoir tourner sans l'exploitation.

## Accès : qui peut appeler quoi

Deux mécanismes distincts, selon qui appelle :

| Appelant | Réglage AWS | Comment il prouve son identité |
|---|---|---|
| **Navigateur** d'un visiteur (la page) | URL de Lambda en `AuthType = NONE`, plus une autorisation `lambda:InvokeFunctionUrl` pour `*` | **un compte Cognito** : la page vérifie le jeton à chaque appel ([infra/COGNITO.md](infra/COGNITO.md)) |
| **Client local** (script, `curl`, Postman) sur une API privée | `AuthType = AWS_IAM`, **sans** autorisation ouverte | il **signe** l'appel en SigV4 avec les identifiants de la session AWS du poste |

Un navigateur n'a pas d'identifiants AWS et ne sait pas signer : `AWS_IAM` est donc impossible dès qu'une Lambda sert la page elle-même. L'ouverture est **délibérée, nommée et temporaire** — la ressource Terraform s'appelle `url-publique-page` (`infra/demo/page.tf`) et son commentaire dit à quelle condition elle sera retirée.

Ce qui borne le risque : un **plafond de 50 questions par jour**, une **concurrence Lambda limitée**, une **alerte de budget**, et des données de championnat publiques.

**Depuis le 25/12/2026, la page demande une connexion.** L'`AuthType` reste `NONE` — Cognito authentifie l'utilisateur de l'application, pas l'appelant AWS — mais la page vérifie le jeton elle-même à chaque appel, et AgentCore le vérifie à son tour. L'inscription libre est fermée : les comptes sont créés par l'administrateur. **Tout le détail, et ce qu'il reste à faire à la main, est dans [infra/COGNITO.md](infra/COGNITO.md).**

Pour lire ce qu'AWS applique réellement, plutôt que ce que le code déclare :

```sh
aws lambda get-function-url-config --function-name <fonction> --query "[FunctionUrl,AuthType]" --output text
aws lambda get-policy --function-name <fonction> --query Policy --output text
```

Une autorisation ajoutée à la main n'apparaît pas dans l'état Terraform et **survit à `terraform destroy`** : toute ouverture passe donc par le code, jamais par la console.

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
| `exploitation/` | la page d'exploitation (Streamlit, sur le poste) : état AWS, coût, boutons de déploiement |
| `donnees/` | la conversion du fichier source en 5 tables |
| `data/source/` | le fichier source de la saison |
| `tests/` | les tests ; `tests/oracle/cas.json` contient les 12 questions de référence et leurs réponses |
| `infra/bootstrap/`, `infra/demo/` | Terraform : le socle (état, registre, livraison, alerte de budget) et l'application |
| `infra/COGNITO.md` | la connexion des utilisateurs : ce que Terraform crée, ce qui reste manuel, ce qui disparaît à la suppression |
| `scripts/` | contrôle des plans Terraform, inventaire AWS en lecture seule, vérification après déploiement |
| `.github/workflows/` | tests sans AWS et boutons « Créer et tester », « Supprimer », « Inventaire » |

## Données

`data/source/1-liga-full.txt` vient de [openfootball/espana](https://github.com/openfootball/espana) (saison 2025-26, commit `2a585f77`), en domaine public (CC0 1.0). Ces données sont tenues par des bénévoles et n'ont pas été comparées aux statistiques officielles.

## Licence

Aucune licence n'est encore choisie pour le code de ce dépôt.
