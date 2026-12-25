/**
 * Le role que prend la chaine de livraison (tranche 5).
 *
 * Aucune cle d'acces n'est creee : GitHub presente un jeton signe, AWS le
 * verifie, et le role n'est accordable qu'a CE depot et a CETTE branche. Une
 * cle, elle, se copie et ne se revoque pas toute seule.
 */

data "aws_caller_identity" "moi" {}

data "aws_partition" "ici" {}

# Le fournisseur est unique par compte. S'il existe deja, l'importer plutot
# que d'en creer un second :
#   terraform import aws_iam_openid_connect_provider.github <arn>
resource "aws_iam_openid_connect_provider" "github" {
  url            = "https://token.actions.githubusercontent.com"
  client_id_list = ["sts.amazonaws.com"]

  # AWS verifie desormais la chaine de certification d'origine ; cette
  # empreinte reste exigee par l'API mais n'est plus ce qui fait foi.
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
}

locals {
  # Laissee vide, l'identite immuable n'existe pas : « compte/depot » suffit.
  identite_depot = var.identite_depot_github != "" ? var.identite_depot_github : var.depot_github
}

data "aws_iam_policy_document" "confiance_github" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    # Le point important : sans cette condition, n'importe quel depot GitHub
    # du monde pourrait prendre ce role.
    #
    # L'identite n'est pas devinee : GitHub emet un sujet immuable, qui porte
    # les numeros internes du compte et du depot, et lui seul fait foi. On le
    # lit par l'API (variables.tf le dit) ; a defaut, « compte/depot » sert
    # de repli pour les depots qui n'ont pas cette forme.
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values = [
        "repo:${local.identite_depot}:ref:refs/heads/${var.branche_deploiement}"
      ]
    }
  }
}

resource "aws_iam_role" "livraison" {
  name                 = "${var.projet}-livraison"
  description          = "Deploie le projet depuis GitHub Actions, par OIDC."
  assume_role_policy   = data.aws_iam_policy_document.confiance_github.json
  max_session_duration = 3600
}

/**
 * Les droits de la livraison.
 *
 * Volontairement limites aux services de ce projet : ce role deploie une
 * demonstration, il n'a aucune raison de pouvoir toucher au reste du compte.
 * Les droits IAM, les plus sensibles, ne portent que sur des noms prefixes
 * par le projet — la livraison ne peut donc pas se fabriquer un role
 * d'administrateur.
 */
data "aws_iam_policy_document" "droits_livraison" {
  statement {
    sid    = "ServicesDuProjet"
    effect = "Allow"
    actions = [
      "s3:*",
      "ecr:*",
      "lambda:*",
      "athena:*",
      "glue:*",
      "logs:*",
      "cognito-idp:*",
      "bedrock-agentcore:*",
      "ssm:*",
      "budgets:*",
      "cloudwatch:*",
      # Inventaire des ressources taguees projet = foot-espagne-agent.
      "tag:GetResources",
      # Se nommer aupres d'ECR Public, d'ou vient l'adaptateur Lambda de la
      # page. Un tirage anonyme est plafonne a 500 Mo par jour : six
      # deploiements dans la soiree ont suffi a le depasser, et la
      # construction echouait sur un 429 « Data limit exceeded »
      # (26/12/2026). Authentifie, le plafond passe a 5 To. Ces deux droits
      # ne donnent acces qu'a des images publiques, en lecture.
      "ecr-public:GetAuthorizationToken",
      "sts:GetServiceBearerToken",
    ]
    resources = ["*"]
  }

  statement {
    sid    = "LireLeCompte"
    effect = "Allow"
    actions = [
      "sts:GetCallerIdentity",
      "iam:ListRoles",
      "iam:GetRole",
      "iam:GetPolicy",
      "iam:GetPolicyVersion",
      "iam:ListRolePolicies",
      "iam:ListAttachedRolePolicies",
      # L'inventaire en lecture seule (verifier.yml) lit aussi les fournisseurs OIDC.
      "iam:ListOpenIDConnectProviders",
    ]
    resources = ["*"]
  }

  statement {
    sid    = "RolesDuProjetSeulement"
    effect = "Allow"
    actions = [
      "iam:CreateRole",
      "iam:DeleteRole",
      "iam:UpdateRole",
      "iam:TagRole",
      "iam:UntagRole",
      "iam:PassRole",
      "iam:AttachRolePolicy",
      "iam:DetachRolePolicy",
      "iam:PutRolePolicy",
      "iam:DeleteRolePolicy",
      # Ecrire une politique ne suffit pas : Terraform la relit pour
      # s'assurer qu'elle a bien ete prise en compte. Sans ce droit, la
      # creation echoue APRES avoir reussi, sur un refus de lecture.
      "iam:GetRolePolicy",
      # Avant de supprimer un role, le fournisseur AWS verifie qu'aucun
      # « profil d'instance » EC2 ne s'en sert - un role attache a une
      # machine ne peut pas disparaitre sans elle. Le projet n'a aucune
      # machine EC2, mais la verification a lieu quand meme. Sans ce droit,
      # la suppression echoue sur « AccessDenied:
      # iam:ListInstanceProfilesForRole » apres avoir deja detruit le reste
      # (constate le 25/12/2026, run 51826990987).
      "iam:ListInstanceProfilesForRole",
    ]
    resources = [
      "arn:${data.aws_partition.ici.partition}:iam::${data.aws_caller_identity.moi.account_id}:role/${var.projet}-*",
    ]
  }

  # La premiere utilisation d'AgentCore sur un compte cree des « roles lies au
  # service », qu'AWS gere lui-meme. Sans ce droit, la creation du runtime
  # echoue sur « Failed creating service linked role » — message qui ne dit ni
  # lequel ni pourquoi. Le nom se lit dans CloudTrail, region us-east-1 :
  #
  #   runtime-identity.bedrock-agentcore.amazonaws.com
  #     -> AWSServiceRoleForBedrockAgentCoreRuntimeIdentity
  #
  # AgentCore se decompose en sous-services, chacun avec son propre principal.
  # D'ou le motif : il couvre la famille, et elle seule. La condition empeche
  # de fabriquer le role lie d'un service etranger au projet.
  statement {
    sid       = "RolesLiesAuxServicesAgentCore"
    effect    = "Allow"
    actions   = ["iam:CreateServiceLinkedRole"]
    resources = ["arn:${data.aws_partition.ici.partition}:iam::${data.aws_caller_identity.moi.account_id}:role/aws-service-role/*bedrock-agentcore.amazonaws.com/*"]

    condition {
      test     = "StringLike"
      variable = "iam:AWSServiceName"
      values   = ["*bedrock-agentcore.amazonaws.com"]
    }
  }

  # Interdit de se modifier soi-meme : sans cela, la livraison pourrait
  # s'accorder tous les droits, et la limite ci-dessus ne vaudrait rien.
  statement {
    sid       = "PasToucherAuRoleDeLivraison"
    effect    = "Deny"
    actions   = ["iam:*"]
    resources = [aws_iam_role.livraison.arn]
  }
}

resource "aws_iam_role_policy" "livraison" {
  name   = "${var.projet}-livraison"
  role   = aws_iam_role.livraison.id
  policy = data.aws_iam_policy_document.droits_livraison.json
}
