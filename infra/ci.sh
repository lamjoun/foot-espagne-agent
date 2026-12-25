#!/usr/bin/env bash
# Commandes communes à GitHub Actions et au poste local :
#   bash infra/ci.sh tests | creer | supprimer | supprimer-socle
#
# creer et supprimer sont appelés par les boutons GitHub Actions. Le socle
# (seau d'état, registre de l'agent, rôle de livraison, OIDC, alerte de
# budget) ne se détruit jamais depuis un bouton : supprimer-socle se lance à
# la main, sur le poste qui garde son état local.
set -euo pipefail
cd "$(dirname "$0")/.."

NOM=foot-espagne-agent
VERSION_TERRAFORM=1.17.3
SOMME_TERRAFORM_AMD64=c020da3e2b9e6ab1484119034bfe4233aa2b1669fc10e2455edded020ccd0510
SOMME_TERRAFORM_ARM64=f776c79bfd8ab9c2ddef36a2a2c27b8b44f9cd0ab56f7e6ce1e39e5884a985db
export AWS_REGION=eu-west-3 AWS_PAGER="" TF_IN_AUTOMATION=1 TF_INPUT=0

titre() { printf '\n=== %s ===\n' "$1"; }

installer_terraform() {
  local dossier="$HOME/.outils-ci" arch somme archive
  case "$(uname -m)" in
    x86_64) arch=amd64; somme="$SOMME_TERRAFORM_AMD64" ;;
    aarch64 | arm64) arch=arm64; somme="$SOMME_TERRAFORM_ARM64" ;;
    *)
      echo "Arrêt : architecture non gérée ($(uname -m))."
      exit 1
      ;;
  esac
  if [ ! -x "$dossier/terraform" ]; then
    titre "Installer Terraform $VERSION_TERRAFORM ($arch)"
    mkdir -p "$dossier"
    archive="$dossier/terraform.zip"
    curl -fsSL -o "$archive" "https://releases.hashicorp.com/terraform/${VERSION_TERRAFORM}/terraform_${VERSION_TERRAFORM}_linux_${arch}.zip"
    echo "$somme  $archive" | sha256sum -c -
    unzip -qo "$archive" terraform -d "$dossier"
    rm "$archive"
  fi
  export PATH="$dossier:$PATH"
}

installer_python() {
  titre "Installer les bibliothèques Python"
  python -m pip install --quiet --disable-pip-version-check ".[dev]"
}

# La cle du modele doit etre dans le coffre AVANT de construire quoi que ce
# soit. Une suppression efface ces deux parametres - c'est voulu, un secret
# n'a rien a faire sur un compte cense etre vide - et la creation suivante
# les retrouve donc absents. L'agent, lui, les lit a son demarrage : sans
# eux le runtime AgentCore meurt sur un ParameterNotFound, apres six
# minutes de construction d'images, et le message ne dit pas ce qui manque
# (constate le 26/12/2026). Mieux vaut refuser en dix secondes.
verifier_parametres() {
  titre "Verifier que la cle du modele est dans le coffre"
  local manquants=""
  local nom
  for nom in cle-api modele-api; do
    if ! aws ssm get-parameter --name "/foot-espagne/${nom}" \
      --query 'Parameter.Name' --output text >/dev/null 2>&1; then
      manquants="${manquants} /foot-espagne/${nom}"
    fi
  done
  if [ -n "$manquants" ]; then
    echo "ARRET : parametre(s) absent(s) du coffre :${manquants}"
    echo "Une suppression les efface. Reposez-les depuis le poste, puis relancez :"
    echo "  powershell -ExecutionPolicy Bypass -File docs\\scripts\\reposer-parametres.ps1"
    exit 1
  fi
  echo "  Coffre : cle-api et modele-api presents"
}

ouvrir_etat() {
  COMPTE=$(aws sts get-caller-identity --query Account --output text)
  # Le seau d'état porte un suffixe aléatoire (unicité mondiale des noms S3) :
  # on le retrouve par son préfixe, sans le recopier dans une variable GitHub.
  local seaux seau
  local -a liste
  seaux=$(aws s3api list-buckets \
    --query "Buckets[?starts_with(Name, 'foot-espagne-etat-')].Name" --output text)
  mapfile -t liste < <(printf '%s\n' "$seaux" | tr '\t' '\n' | grep -v '^None$' | sed '/^$/d')
  if [ "${#liste[@]}" -ne 1 ]; then
    echo "Arrêt : un seul seau d'état foot-espagne-etat-* attendu (trouvé ${#liste[@]})."
    echo "Le socle (infra/bootstrap) est-il appliqué ?"
    exit 1
  fi
  seau="${liste[0]}"
  titre "Ouvrir l'état Terraform (seau $seau)"
  terraform -chdir=infra/demo init -no-color -lockfile=readonly \
    -backend-config="bucket=${seau}"
}

image_dans_ecr() {
  local depot="$1" etiquette="$2"
  [ -n "$(aws ecr batch-get-image --repository-name "$depot" \
    --image-ids "imageTag=$etiquette" \
    --query 'images[].imageId.imageTag' --output text)" ]
}

preparer_tables() {
  # data/tables/ n'est pas commite : Terraform le lit (filemd5 des CSV) et le
  # verificateur y compte les lignes de reference.
  titre "Préparer les tables de la démo (non commitées)"
  python donnees/convertir.py data/source/1-liga-full.txt data/tables
}

tests() {
  installer_python
  preparer_tables
  titre "Tests Python"
  python -m pytest -q
  installer_terraform
  titre "Contrôles Terraform, sans compte AWS"
  terraform fmt -check -recursive infra
  local dossier
  for dossier in bootstrap demo; do
    terraform -chdir="infra/$dossier" init -no-color -backend=false -lockfile=readonly
    terraform -chdir="infra/$dossier" validate -no-color
    terraform -chdir="infra/$dossier" test -no-color
  done
  # Le vrai état s'ouvre ensuite sans trace de cette préparation.
  rm -rf infra/demo/.terraform infra/bootstrap/.terraform
}

creer() {
  local commit version registre image_agent image_page
  commit=${GITHUB_SHA:-${CODEBUILD_RESOLVED_SOURCE_VERSION:-$(git rev-parse HEAD)}}
  version=${commit:0:12}
  installer_python
  preparer_tables
  installer_terraform
  ouvrir_etat
  verifier_parametres
  registre="${COMPTE}.dkr.ecr.${AWS_REGION}.amazonaws.com"
  image_agent="${registre}/${NOM}:${version}"
  image_page="${registre}/${NOM}-page:${version}"

  # Les deux images se construisent EN PARALLELE. Elles ne dependent pas
  # l'une de l'autre, et l'envoi vers ECR est long : en serie, elles
  # coutaient 2 min 30 sur un deploiement de 13 min 30 (mesure du
  # 25/12/2026). La seule contrainte est que le registre de la page existe
  # avant l'envoi : il se cree pendant que l'image agent part.
  aws ecr get-login-password | docker login --username AWS --password-stdin "$registre"

  # Se nommer aussi aupres d'ECR Public, d'ou vient l'adaptateur Lambda de
  # la page. Anonyme, le tirage est plafonne a 500 Mo par jour, et six
  # deploiements dans une soiree l'ont depasse : « 429 Too Many Requests -
  # Data limit exceeded » (26/12/2026). Authentifie, le plafond est de 5 To.
  # ECR Public ne s'authentifie qu'en us-east-1, quelle que soit la region
  # ou l'on travaille. Un echec ici n'arrete pas le deploiement : le tirage
  # anonyme peut tres bien suffire, et mieux vaut essayer de construire.
  aws ecr-public get-login-password --region us-east-1 \
    | docker login --username AWS --password-stdin public.ecr.aws \
    || echo "Avertissement : ECR Public non authentifie, tirage anonyme (500 Mo/jour)."

  pid_agent=""
  if image_dans_ecr "$NOM" "$version"; then
    titre "L'image agent $version est déjà dans ECR"
  else
    titre "Construire et envoyer l'image agent $version (ARM64), en parallèle"
    docker buildx build --platform linux/arm64 --provenance=false \
      -t "$image_agent" --push . &
    pid_agent=$!
  fi

  # Le registre de la page appartient à la pile applicative : il part avec
  # elle à la suppression. Il doit exister avant de pouvoir y pousser l'image
  # que la Lambda référencera ; on ne crée donc d'abord que ce registre.
  if ! aws ecr describe-repositories --repository-names "${NOM}-page" >/dev/null 2>&1; then
    titre "Créer le registre de la page"
    terraform -chdir=infra/demo plan -no-color -lock-timeout=60s \
      -target=aws_ecr_repository.page -var="version_image=$version" -out=registre.tfplan
    terraform -chdir=infra/demo show -json registre.tfplan | python -m scripts.controler_plan
    terraform -chdir=infra/demo apply -no-color -lock-timeout=60s registre.tfplan
  fi

  pid_page=""
  if image_dans_ecr "${NOM}-page" "$version"; then
    titre "L'image page $version est déjà dans ECR"
  else
    titre "Construire et envoyer l'image page $version (ARM64), en parallèle"
    docker buildx build --platform linux/arm64 --provenance=false \
      -f page/Dockerfile -t "$image_page" --push page &
    pid_page=$!
  fi

  # Attendre les deux, et echouer si l'une des deux a echoue : sans ce
  # controle, un envoi rate passerait inapercu et Terraform deploierait une
  # image absente.
  for nom_pid in "agent:$pid_agent" "page:$pid_page"; do
    quoi="${nom_pid%%:*}"
    pid="${nom_pid##*:}"
    [ -z "$pid" ] && continue
    if ! wait "$pid"; then
      echo "Arret : la construction de l'image $quoi a echoue." >&2
      exit 1
    fi
    titre "Image $quoi $version envoyée"
  done

  titre "Préparer les changements"
  terraform -chdir=infra/demo plan -no-color -lock-timeout=60s \
    -var="version_image=$version" -out=demo.tfplan
  # Créer ne doit jamais supprimer : les données seraient perdues sans accord.
  terraform -chdir=infra/demo show -json demo.tfplan | python -m scripts.controler_plan

  titre "Appliquer les changements"
  terraform -chdir=infra/demo apply -no-color -lock-timeout=60s demo.tfplan

  titre "Tester sur AWS"
  python -m scripts.verifier_aws

  titre "Terminé : version $version en place"
  printf "Page : "
  terraform -chdir=infra/demo output -raw url_page
  printf '\n'
}

supprimer() {
  if [ "${CONFIRMATION:-}" != "SUPPRIMER" ]; then
    echo "Arrêt : écris SUPPRIMER en majuscules pour confirmer. Rien n'a été supprimé."
    exit 1
  fi
  installer_python
  preparer_tables
  installer_terraform
  ouvrir_etat
  titre "Supprimer l'application et ses données"
  terraform -chdir=infra/demo destroy -no-color -lock-timeout=60s -auto-approve \
    -var="version_image=suppression"
  local reste
  reste=$(terraform -chdir=infra/demo state list)
  if [ -n "$reste" ]; then
    printf 'Il reste des ressources :\n%s\n' "$reste"
    exit 1
  fi

  titre "Supprimer ce qui vit hors de l'état Terraform"
  # Journaux AgentCore : créés par le runtime lui-même, donc absents de l'état.
  local journal
  while IFS= read -r journal; do
    [ -n "$journal" ] || continue
    aws logs delete-log-group --log-group-name "$journal" >/dev/null 2>&1 || true
  done < <(aws logs describe-log-groups \
    --log-group-name-prefix /aws/bedrock-agentcore/runtimes/foot_espagne \
    --query 'logGroups[].logGroupName' --output text | tr '\t' '\n')
  # Parametres SSM du projet : cle LLM, modele et configuration Cognito.
  local parametre
  while IFS= read -r parametre; do
    [ -n "$parametre" ] || continue
    aws ssm delete-parameter --name "$parametre" >/dev/null 2>&1 || true
  # « describe-parameters », avec un tiret : avec le tiret bas de Python, la
  # CLI repond « Found invalid choice » et, la commande etant la source d'une
  # boucle, l'erreur termine tout le script. Constate le 25/12/2026 : la
  # suppression avait pourtant reussi (27 ressources detruites), mais le
  # bouton s'affichait en echec et les parametres SSM restaient.
  done < <(aws ssm describe-parameters \
    --parameter-filters '[{"Key":"Name","Option":"BeginsWith","Values":["/foot-espagne"]}]' \
    --query 'Parameters[].Name' --output text | tr '\t' '\n')

  titre "Vérifier qu'il ne reste que le socle"
  python -m scripts.inventaire_aws --attendu socle
  echo "Le socle reste en place : seau d'état, registre de l'agent, rôle de livraison, OIDC, alerte de budget."
  echo "Il se supprime à la main : CONFIRMATION=SUPPRIMER-SOCLE bash infra/ci.sh supprimer-socle"
}

supprimer_socle() {
  if [ "${CONFIRMATION:-}" != "SUPPRIMER-SOCLE" ]; then
    echo "Arrêt : écris SUPPRIMER-SOCLE en majuscules pour confirmer. Rien n'a été supprimé."
    exit 1
  fi
  installer_python
  installer_terraform

  # Ne jamais détruire le seau d'état tant que l'application l'utilise.
  titre "Vérifier que l'application est bien supprimée"
  python -m scripts.inventaire_aws --attendu socle

  # L'état du bootstrap est local : ce dossier ne vit que sur le poste.
  titre "Ouvrir l'état local du socle"
  terraform -chdir=infra/bootstrap init -no-color -lockfile=readonly
  titre "Supprimer le socle"
  terraform -chdir=infra/bootstrap destroy -no-color -lock-timeout=60s -auto-approve
  local reste
  reste=$(terraform -chdir=infra/bootstrap state list)
  if [ -n "$reste" ]; then
    printf 'Il reste des ressources du socle :\n%s\n' "$reste"
    exit 1
  fi

  titre "Vérifier qu'il ne reste aucune ressource du projet"
  python -m scripts.inventaire_aws --attendu rien
  echo "Socle supprimé : plus aucune ressource du projet sur AWS."
}

case "${1:-}" in
  tests | creer | supprimer) "$1" ;;
  supprimer-socle) supprimer_socle ;;
  *)
    echo "Usage : bash infra/ci.sh tests | creer | supprimer | supprimer-socle"
    exit 2
    ;;
esac
