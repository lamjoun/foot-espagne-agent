/**
 * Phase 2 : la connexion des utilisateurs de la page.
 *
 * Rien n'est cree par defaut (var.avec_cognito = false). En phase 1, la page
 * est ouverte et bordee par le plafond, la concurrence reservee et une URL
 * non publiee. Quand le commanditaire passe en phase 2 :
 *   - un pool Cognito et un client public (sans secret) sont crees ;
 *   - le runtime AgentCore recoit un authorizer JWT qui verifie les jetons
 *     de ce pool (agent.tf) ;
 *   - la page lit l'identifiant du pool, du client et l'adresse du domaine
 *     heberge dans SSM (/api/config), et relaie le Bearer de l'utilisateur.
 *
 * Aucun compte n'est cree ici et l'inscription libre est fermee : les
 * utilisateurs sont crees a la main par l'administrateur (console ou CLI),
 * pour que le plafond de 50 questions par jour ne soit pas partage avec des
 * inconnus.
 */

locals {
  # Suffixes des parametres SSM lus par la page (/api/config).
  cognito_parametres = ["pool", "client", "domaine"]

  valeurs_cognito = var.avec_cognito ? {
    pool    = aws_cognito_user_pool.page[0].id
    client  = aws_cognito_user_pool_client.page[0].id
    domaine = "https://${aws_cognito_user_pool_domain.page[0].domain}.auth.${local.region}.amazoncognito.com"
  } : {}
}

resource "aws_cognito_user_pool" "page" {
  count = var.avec_cognito ? 1 : 0

  name = "${local.nom}-utilisateurs"

  # Connexion par adresse electronique, verifiee par code.
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  # Personne ne s'inscrit tout seul : comptes crees par l'administrateur.
  admin_create_user_config {
    allow_admin_create_user_only = true
  }

  password_policy {
    minimum_length                   = 12
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 7
  }

  schema {
    name                     = "email"
    attribute_data_type      = "String"
    required                 = true
    mutable                  = true
    developer_only_attribute = false

    string_attribute_constraints {
      min_length = 5
      max_length = 254
    }
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }
}

resource "aws_cognito_user_pool_domain" "page" {
  count = var.avec_cognito ? 1 : 0

  # Prefixe unique sur tout Cognito : le numero de compte le garantit.
  domain       = "${local.nom}-${local.compte}"
  user_pool_id = aws_cognito_user_pool.page[0].id
}

resource "aws_cognito_user_pool_client" "page" {
  count = var.avec_cognito ? 1 : 0

  name         = "${local.nom}-page"
  user_pool_id = aws_cognito_user_pool.page[0].id

  # Client public : une page statique ne peut pas garder un secret.
  generate_secret = false

  explicit_auth_flows = [
    "ALLOW_USER_SRP_AUTH",
    "ALLOW_REFRESH_TOKEN_AUTH",
  ]

  # Flux « code + PKCE » du domaine heberge.
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid", "email", "profile"]
  supported_identity_providers         = ["COGNITO"]

  callback_urls = [aws_lambda_function_url.page.function_url]
  logout_urls   = [aws_lambda_function_url.page.function_url]

  prevent_user_existence_errors = "ENABLED"
}

# La page lit ces valeurs par /api/config : aucune n'est un secret.
# Declarees dans Terraform pour partir avec l'application a sa suppression.
resource "aws_ssm_parameter" "cognito" {
  for_each = local.valeurs_cognito

  name        = "${local.prefixe_ssm}/page-cognito-${each.key}"
  description = "Configuration Cognito de la page (phase 2) : ${each.key}."
  type        = "String"
  value       = each.value
}
