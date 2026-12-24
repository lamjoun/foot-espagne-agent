/**
 * L'alerte de budget.
 *
 * Elle est creee AVANT toute autre ressource du projet : c'est la premiere
 * case de la tranche 1. Elle previent, elle ne bloque rien, et elle arrive
 * avec du retard — ce n'est donc pas une protection, c'est un garde-fou.
 *
 * Piege evite ici : Claude est facture par AWS Marketplace, sous le nom du
 * fournisseur et non sous Bedrock. Une alerte filtree sur le service
 * « Bedrock » ne verrait donc pas la depense du modele. Celle-ci porte sur
 * TOUT le compte, sans aucun filtre.
 *
 * Un budget personnel existe deja sur ce compte et ne nous appartient pas :
 * celui-ci est distinct, et nomme d'apres le projet.
 */

resource "aws_budgets_budget" "projet" {
  name         = "${var.projet}-alerte"
  budget_type  = "COST"
  limit_amount = tostring(var.budget_mensuel)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # On previent tot, puis a l'approche, puis au depassement.
  dynamic "notification" {
    for_each = [50, 80, 100]

    content {
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      notification_type          = "ACTUAL"
      subscriber_email_addresses = [var.courriel_alerte]
    }
  }

  # La depense constatee arrive avec plusieurs heures de retard. La prevision
  # est le seul avertissement qui puisse etre utile le jour meme.
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.courriel_alerte]
  }
}
