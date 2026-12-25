variable "version_image" {
  description = "Etiquette des images a deployer (agent et page), deja presentes dans ECR."
  type        = string
}

variable "avec_cognito" {
  description = <<-TEXTE
    Phase 2 : connexion Cognito, jeton verifie par la page a chaque appel
    puis par AgentCore. Devenu le defaut le 25/12/2026, la phase 1 ayant
    ete validee de bout en bout.

    A false, la page revient a la phase 1 : ouverte, bordee par le plafond
    de questions, la concurrence reservee et l'alerte de budget, la Lambda
    signant elle-meme ses appels a AgentCore. Ce retour reste teste
    (tests/plan.tftest.hcl), pour qu'il soit toujours possible de montrer
    la demonstration sans compte a creer.
  TEXTE
  type        = bool
  default     = true
}

variable "concurrence_page" {
  description = <<-TEXTE
    Executions simultanees reservees a la Lambda de la page. Elle sert les
    questions mais aussi tous les fichiers statiques de Next : a 2, un seul
    visiteur etait deja limite (429). 10 laisse passer plusieurs visiteurs
    sans ouvrir la porte a une facture : le plafond de questions par jour,
    lui, ne bouge pas.
  TEXTE
  type        = number
  default     = 10

  validation {
    condition     = var.concurrence_page >= 2 && var.concurrence_page <= 50
    error_message = "La concurrence de la page doit rester entre 2 et 50."
  }
}

variable "modeles_indisponibles" {
  description = <<-TEXTE
    Les modeles qu'on sait hors service, sous la forme « cle:raison »
    (plusieurs separes par une barre verticale). La page l'annonce et
    n'appelle pas l'agent : un message de panne passagere ferait attendre
    pour rien. Vider cette variable le jour ou Bedrock repond.
  TEXTE
  type        = string
  default     = "bedrock:Bedrock n'est pas disponible : l'accès aux modèles n'est pas encore activé sur ce compte AWS (demande en cours chez AWS). Choisis « API » pour poser ta question."
}

variable "modele_bedrock" {
  description = "Chemin LiteLLM du modele Bedrock propose en repli du modele API."
  type        = string
  default     = "bedrock/eu.anthropic.claude-haiku-5-5"
}
