output "url_page" {
  description = "L'adresse de la page (URL de fonction Lambda, a ouvrir dans un navigateur)."
  value       = aws_lambda_function_url.page.function_url
}

output "arn_agent" {
  description = "L'ARN du runtime AgentCore de l'agent."
  value       = aws_bedrockagentcore_agent_runtime.agent.agent_runtime_arn
}

output "point_entree_agent" {
  description = "L'ARN du point d'entree du runtime appele par la page."
  value       = aws_bedrockagentcore_agent_runtime_endpoint.agent.agent_runtime_endpoint_arn
}

output "bucket_donnees" {
  description = "Le seau des tables, des resultats Athena et du compteur."
  value       = aws_s3_bucket.donnees.id
}

output "base_glue" {
  description = "La base Glue qui expose les 5 tables a Athena."
  value       = aws_glue_catalog_database.foot.name
}

output "groupe_athena" {
  description = "Le groupe de travail Athena (plafond de lecture 50 Mo)."
  value       = aws_athena_workgroup.demo.name
}

output "registre_page" {
  description = "Le registre ECR de l'image de la page."
  value       = aws_ecr_repository.page.repository_url
}
