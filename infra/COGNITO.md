# La connexion des utilisateurs, concrètement

Comment la page passe d'« ouverte à tous » à « il faut un compte » : ce que
Terraform crée, où, ce qu'il reste à faire à la main, et ce qui disparaît.

## 1. Le socle ne contient rien de Cognito

Le socle (`infra/bootstrap`) crée 12 ressources qui survivent à tout :
le seau d'état Terraform, le registre d'images de l'agent, le fournisseur
OIDC de GitHub, le rôle de livraison, l'alerte de budget. **Aucune ne
concerne la connexion.**

C'est délibéré. Un groupe d'utilisateurs placé dans le socle survivrait aux
suppressions de l'application, et des comptes continueraient d'exister pour
une application qui n'est plus là. Le choix inverse a son prix, dit plus bas.

## 2. Tout Cognito est dans l'application, derrière un seul interrupteur

`infra/demo/cognito.tf`, `avec_cognito` (défaut : `true` depuis le
25/12/2026). À `false`, **aucune de ces ressources n'existe** et la page
redevient ouverte — ce retour est testé (`tests/plan.tftest.hcl`), pour
pouvoir toujours montrer la démonstration sans compte à créer.

| Ressource | Ce qu'elle fait |
|---|---|
| `aws_cognito_user_pool.page` | L'annuaire : adresses, mots de passe, états des comptes. Inscription libre **fermée** (`allow_admin_create_user_only`), mot de passe de 12 caractères, provisoire valable 7 jours |
| `aws_cognito_user_pool_domain.page` | L'écran de connexion hébergé par AWS. Préfixe `foot-espagne-agent-<compte>` : il doit être unique sur tout Cognito, le numéro de compte le garantit |
| `aws_cognito_user_pool_client.page` | L'application déclarée auprès du pool. **Sans secret** (`generate_secret = false`) : une page tournant dans un navigateur ne peut rien garder de secret |
| `aws_ssm_parameter.cognito` (×3) | `pool`, `client`, `domaine`, lus par la page à l'exécution |
| `aws_ssm_parameter.agentcore_arn` | L'adresse du runtime, pour la même raison (voir § 5) |
| `authorizer_configuration` sur le runtime | AgentCore vérifie lui-même les jetons de ce pool (`agent.tf`) |

Les trois paramètres SSM **ne sont pas des secrets** : l'identifiant d'un
client public et l'adresse d'un domaine hébergé sont visibles de tout
navigateur qui se connecte. Ils sont dans le coffre pour une autre raison,
expliquée au § 5.

## 3. Ce que fait le déploiement, et ce qu'il ne fait pas

Le bouton « Créer » fait **tout l'outillage** : pool, domaine, client,
paramètres, autoriseur sur le runtime, image de la page qui sait se
connecter. Il vérifie ensuite que la page **refuse** bien un visiteur sans
jeton, et même un jeton inventé.

Il ne fait **pas** une seule chose : **créer les comptes**. Aucun n'existe
après un déploiement, et personne ne peut s'inscrire seul.

```powershell
powershell -ExecutionPolicy Bypass -File docs\scripts\creer-utilisateur.ps1 -Adresse quelquun@exemple.fr
powershell -ExecutionPolicy Bypass -File docs\scripts\creer-utilisateur.ps1 -Lister
powershell -ExecutionPolicy Bypass -File docs\scripts\creer-utilisateur.ps1 -Adresse quelquun@exemple.fr -Supprimer
```

Le script de confort vit avec la documentation locale ; l'équivalent en CLI AWS, depuis un poste authentifié, est :

```sh
POOL=$(aws cognito-idp list-user-pools --max-results 60 \
  --query "UserPools[?Name=='foot-espagne-agent-utilisateurs'].Id | [0]" --output text)
aws cognito-idp admin-create-user \
  --user-pool-id "$POOL" --username quelquun@exemple.fr \
  --user-attributes Name=email,Value=quelquun@exemple.fr Name=email_verified,Value=true \
  --desired-delivery-mediums EMAIL
```

Cognito envoie un mot de passe provisoire depuis `no-reply@verificationemail.com`
(son envoi par défaut, non personnalisé — il finit souvent dans les
indésirables). À la première connexion, la personne choisit le sien.

Le script retrouve le pool **par son nom**, jamais par son identifiant :
celui-ci change à chaque recréation de l'application, et le recopier serait
une source d'erreur certaine.

## 4. Ce qui se passe quand quelqu'un se connecte

1. La page interroge `/api/config`. Pas de configuration → elle reste
   ouverte, exactement comme en phase 1. C'est ce qui permet de livrer ce
   code avant d'activer Cognito, puis de basculer par une seule variable.
2. « Se connecter » envoie sur l'écran de Cognito, en **code + PKCE** : la
   page tire un nombre au hasard et n'en envoie que l'empreinte SHA-256,
   puis révèle le nombre au retour. Qui intercepterait le code ne pourrait
   rien en faire. La page n'affiche **jamais de champ mot de passe** —
   Cognito traite seul le premier mot de passe, l'oubli et le
   renouvellement, qu'il faudrait sinon réécrire.
3. Au retour, la page échange le code contre un jeton, après avoir vérifié
   que l'état renvoyé est celui qu'elle avait rangé — sans quoi un tiers
   pourrait faire aboutir sa propre connexion dans l'onglet d'un autre.
4. Le jeton va dans `sessionStorage` : effacé à la fermeture de l'onglet,
   et **jamais dans un cookie**, donc rien ne part tout seul vers un autre
   site. Renouvelé une minute avant son échéance.
5. Chaque appel porte `Authorization: Bearer …`. **Notre route le vérifie**
   (signature RS256 contre les clés publiques du pool, émetteur, expiration,
   usage, client), **puis AgentCore le vérifie à son tour**. Deux contrôles,
   parce qu'ils ne protègent pas la même chose : AgentCore protège l'agent,
   le nôtre protège aussi `/api/plafond` — le compteur du jour ne regarde
   pas un inconnu.

L'URL de la Lambda reste en `AuthType = NONE` : Cognito authentifie
l'utilisateur de l'application, pas l'appelant AWS. Un navigateur ne sait
pas signer en SigV4. Le contrôle est dans la page, pas devant elle.

## 5. Pourquoi la configuration passe par le coffre et non par l'environnement

Parce que Terraform refuse le contraire, et il a raison. La boucle est
celle-ci :

> le runtime doit nommer le client Cognito (AgentCore **refuse** un
> autoriseur JWT sans `allowedClients`) → le client déclare l'adresse de
> retour, c'est-à-dire l'URL de la page → cette URL dépend de la Lambda →
> qui connaissait l'ARN du runtime.

Elle est ouverte en deux endroits : l'ARN du runtime et la configuration
Cognito passent par SSM, lus à l'exécution ; et la politique IAM de la page
écrit l'ARN en clair avec un joker (`runtime/foot_espagne_agent-*`),
AgentCore ajoutant son propre suffixe au nom que nous donnons.

Quand une ressource doit connaître l'adresse de celle qui l'appelle, le
détour par le coffre n'est pas un contournement : c'est la seule forme qui
tienne.

## 6. Ce qui disparaît, et ce qu'il faut savoir avant de supprimer

**Le bouton « Supprimer » emporte le pool, donc tous les comptes.** C'est la
contrepartie assumée du § 1 : rien ne survit à une application qui n'existe
plus, mais après chaque recréation **les comptes sont à refaire**. Pour une
démonstration à quelques comptes, c'est le bon compromis ; il serait à
revoir le jour où il y aurait de vrais utilisateurs. Le cycle complet
suppression → recréation a été rejoué de bout en bout le 26/12/2026 : pool
et comptes sont bien partis avec l'application, puis ont été recréés.

Les paramètres SSM `cle-api` et `modele-api`, eux, suivent une autre règle :
un déploiement ne les touche pas, **seule une suppression les efface**.

**L'ordre compte** : l'agent lit la clé à son démarrage, donc elle doit être
reposée **avant** la création suivante, sinon le runtime AgentCore meurt sur
un `ParameterNotFound` — et le message d'AWS (« the runtime process exited
unexpectedly ») ne dit pas lequel. Depuis le 26/12/2026, `ci.sh` refuse en
dix secondes plutôt que d'échouer après six minutes de construction.

La séquence sûre est donc : **supprimer → reposer les paramètres → créer →
recréer les comptes**.

## 7. Ce qui n'est plus vérifié automatiquement

En phase 1, le déploiement posait une **vraie question** à la page. Fermée,
elle lui répond 401 — la bonne réponse. Lui faire poser la question
demanderait un compte et son mot de passe dans le dépôt : publier la clé de
la maison pour vérifier que la porte ferme.

La vérification contrôle donc ce qui se contrôle sans secret — la page
s'affiche, elle annonce son pool, ses deux routes refusent un visiteur sans
jeton, un jeton inventé est refusé aussi. **Poser une question reste à faire
à la main, connecté, après chaque déploiement.** C'est le seul geste manuel
qui subsiste, et il est volontaire.
