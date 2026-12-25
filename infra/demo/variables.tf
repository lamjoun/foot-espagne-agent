variable "version_image" {
  description = "Etiquette des images a deployer (agent et page), deja presentes dans ECR."
  type        = string
}

variable "avec_cognito" {
  description = <<-TEXTE
    Phase 2 : connexion Cognito et jeton verifie par AgentCore. Par defaut
    (phase 1), la page est ouverte avec ses garde-fous (plafond, concurrence
    reservee, URL non publiee) et la Lambda signe ses appels a AgentCore.
  TEXTE
  type        = bool
  default     = false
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
