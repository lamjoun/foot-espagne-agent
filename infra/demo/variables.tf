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

variable "modele_bedrock" {
  description = "Chemin LiteLLM du modele Bedrock propose en repli du modele API."
  type        = string
  default     = "bedrock/eu.anthropic.claude-haiku-5-5"
}
