terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }

    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # L'etat du bootstrap reste sur le poste : il cree lui-meme le seau qui
  # accueillera l'etat du reste. Ne pas le perdre, sinon ces ressources
  # devront etre reprises a la main avant d'etre detruites.
  backend "local" {}
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      projet   = var.projet
      gere_par = "terraform"
      pile     = "bootstrap"
      ephemere = "oui"
    }
  }
}
