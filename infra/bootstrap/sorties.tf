output "seau_etat" {
  description = "Le seau ou le reste du projet rangera son etat Terraform."
  value       = aws_s3_bucket.etat.id
}

output "registre_agent" {
  description = "L'adresse ou pousser l'image de l'agent."
  value       = aws_ecr_repository.agent.repository_url
}

output "identite_approuvee" {
  description = <<-TEXTE
    La seule identite GitHub qui puisse prendre le role de livraison. A
    comparer avec ce que GitHub emet reellement :

      gh api repos/<compte>/<depot>/actions/oidc/customization/sub

    Un ecart entre les deux est la cause la plus frequente d'un refus
    sts:AssumeRoleWithWebIdentity.
  TEXTE
  value       = "repo:${local.identite_depot}:ref:refs/heads/${var.branche_deploiement}"
}

output "role_livraison" {
  description = "Le role a declarer dans GitHub Actions."
  value       = aws_iam_role.livraison.arn
}

output "configuration_arriere_plan" {
  description = <<-TEXTE
    A recopier dans infra/demo pour que son etat aille dans le seau.
    Le verrou ne demande pas de table : le seau suffit.
  TEXTE
  value       = <<-TEXTE
    terraform init \
      -backend-config="bucket=${aws_s3_bucket.etat.id}" \
      -backend-config="key=demo/terraform.tfstate" \
      -backend-config="region=${var.region}" \
      -backend-config="use_lockfile=true"
  TEXTE
}
