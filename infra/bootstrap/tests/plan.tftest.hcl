# Plan simule, sans compte AWS : terraform test
mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_data "aws_partition" {
    defaults = {
      partition = "aws"
    }
  }
}

variables {
  courriel_alerte = "alerte@example.com"
  depot_github    = "lamjoun/foot-espagne-agent"
}

run "socle" {
  command = plan

  assert {
    condition     = aws_budgets_budget.projet.limit_amount == "10"
    error_message = "L'alerte doit etre a 10 $."
  }
  assert {
    condition     = length(aws_budgets_budget.projet.notification) == 4
    error_message = "Trois seuils constates (50, 80, 100 %) et une prevision sont attendus, sans filtre de service."
  }
  assert {
    condition     = aws_s3_bucket.etat.force_destroy && aws_ecr_repository.agent.force_delete
    error_message = "Le socle doit pouvoir etre detruit."
  }
  assert {
    condition     = aws_ecr_repository.agent.name == "foot-espagne-agent" && aws_ecr_repository.agent.image_tag_mutability == "IMMUTABLE"
    error_message = "Le registre de l'agent porte le nom du projet et refuse les etiquettes mutables."
  }
  assert {
    condition     = aws_iam_openid_connect_provider.github.url == "https://token.actions.githubusercontent.com" && length(aws_iam_openid_connect_provider.github.client_id_list) == 1 && aws_iam_role.livraison.name == "foot-espagne-livraison"
    error_message = "Le role de livraison et son fournisseur OIDC sont attendus."
  }
}
