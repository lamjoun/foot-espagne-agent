terraform {
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # Le nom du seau vient du socle :
  #   terraform init -backend-config="bucket=..."
  # Le verrou est porte par le seau (use_lockfile), sans table dediee.
  backend "s3" {
    key          = "demo/terraform.tfstate"
    region       = "eu-west-3"
    use_lockfile = true
  }
}

provider "aws" {
  region = "eu-west-3"

  # Etiquette du projet, exigee par le brief : l'inventaire de suppression la
  # cherche sur tous les services.
  default_tags {
    tags = {
      projet = "foot-espagne-agent"
    }
  }
}

data "aws_caller_identity" "courant" {}

data "aws_partition" "courant" {}

locals {
  nom       = "foot-espagne-agent"
  compte    = data.aws_caller_identity.courant.account_id
  partition = data.aws_partition.courant.partition
  region    = "eu-west-3"

  # Les parametres SSM de la cle LLM et du modele sont hors etat Terraform :
  # ils sont deposes a la main, sous ce prefixe neutre.
  prefixe_ssm = "/foot-espagne"
}
