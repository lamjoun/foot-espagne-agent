variable "projet" {
  description = "Prefixe de tous les noms de ressources."
  type        = string
  default     = "foot-espagne"
}

variable "region" {
  description = "Region AWS. Le modele est appele par un profil europeen."
  type        = string
  default     = "eu-west-3"
}

variable "courriel_alerte" {
  description = <<-TEXTE
    L'adresse qui recoit l'alerte de budget. Aucune valeur par defaut : une
    adresse est une donnee personnelle, elle n'a rien a faire dans le depot.
    A fournir dans un fichier .tfvars local, jamais commite.
  TEXTE
  type        = string

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.courriel_alerte))
    error_message = "courriel_alerte doit etre une adresse electronique."
  }
}

variable "budget_mensuel" {
  description = "Plafond d'alerte, en dollars par mois."
  type        = number
  default     = 10

  validation {
    condition     = var.budget_mensuel > 0 && var.budget_mensuel <= 20
    error_message = "Le budget doit rester entre 0 et 20 dollars : au-dela, ce n'est plus ce projet."
  }
}

variable "depot_github" {
  description = <<-TEXTE
    Le depot autorise a deployer, sous la forme « compte/depot ». La chaine
    de livraison de la tranche 5 s'authentifie par OIDC : aucune cle d'acces
    n'est creee, et ce depot est le seul a pouvoir prendre le role.
  TEXTE
  type        = string

  validation {
    condition     = can(regex("^[\\w.-]+/[\\w.-]+$", var.depot_github))
    error_message = "depot_github doit etre de la forme « compte/depot »."
  }
}

variable "identite_depot_github" {
  description = <<-TEXTE
    L'identite que GitHub ecrit vraiment dans son jeton, quand elle differe
    de « compte/depot ». GitHub emet desormais un sujet immuable, qui porte
    les numeros internes du compte et du depot :

      repo:compte@1234567/depot@7654321:ref:refs/heads/main

    Laisser vide fait confiance a « compte/depot », ce qui convient aux
    depots qui n'ont pas cette forme. La valeur se lit sans deviner :

      gh api repos/<compte>/<depot>/actions/oidc/customization/sub

    et c'est le champ « sub_claim_prefix ». Se tromper ici ne casse rien
    tout de suite : le role est cree, et c'est la chaine de livraison qui
    echoue plus tard sur sts:AssumeRoleWithWebIdentity.
  TEXTE
  type        = string
  default     = ""

  validation {
    condition     = var.identite_depot_github == "" || can(regex("^[\\w.@-]+/[\\w.@-]+$", var.identite_depot_github))
    error_message = "identite_depot_github doit etre de la forme « compte[@numero]/depot[@numero] »."
  }
}

variable "branche_deploiement" {
  description = "La seule branche depuis laquelle la livraison est permise."
  type        = string
  default     = "main"
}
