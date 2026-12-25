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
  mock_data "aws_ecr_repository" {
    defaults = {
      arn            = "arn:aws:ecr:eu-west-3:123456789012:repository/foot-espagne-agent"
      repository_url = "123456789012.dkr.ecr.eu-west-3.amazonaws.com/foot-espagne-agent"
    }
  }
}

variables {
  version_image = "test"
}

run "phase1_sans_cognito" {
  command = plan

  # Explicite depuis que la phase 2 est devenue le defaut : ce cas verifie
  # qu'on peut encore revenir a une page ouverte, par une seule variable.
  variables {
    avec_cognito = false
  }

  assert {
    condition     = aws_lambda_function_url.page.authorization_type == "NONE" && aws_lambda_function_url.page.invoke_mode == "RESPONSE_STREAM"
    error_message = "La page doit etre joignable sans Cognito en phase 1, en reponse streamee."
  }
  assert {
    # Bornee, mais assez haut pour servir les fichiers statiques de Next :
    # a 2, un seul visiteur recevait des 429 (constate le 25/12/2026).
    condition     = aws_lambda_function.page.reserved_concurrent_executions == 10
    error_message = "La page doit garder une concurrence reservee bornee, mais superieure a 2."
  }
  assert {
    condition     = length(aws_cognito_user_pool.page) == 0 && length(aws_ssm_parameter.cognito) == 0
    error_message = "Aucun Cognito ne doit etre cree en phase 1."
  }
  assert {
    condition     = aws_lambda_function.page.environment[0].variables["AGENTCORE_AUTH"] == "sigv4" && aws_lambda_function.page.environment[0].variables["MOTEUR"] == "athena" && aws_lambda_function.page.environment[0].variables["MODELES_PAGE"] == "api,bedrock"
    error_message = "La page doit signer ses appels AgentCore et interroger Athena avec la liste fermee des modeles."
  }
  assert {
    condition     = aws_lambda_function.page.environment[0].variables["AWS_LWA_INVOKE_MODE"] == "response_stream" && aws_lambda_function_url.page.invoke_mode == "RESPONSE_STREAM"
    error_message = "Le Lambda Web Adapter et l'URL de fonction doivent tous deux etre en reponse streamee."
  }
  assert {
    condition     = length(aws_glue_catalog_table.tables) == 5
    error_message = "Cinq tables Glue sont attendues."
  }
  assert {
    condition     = aws_s3_bucket.donnees.force_destroy && aws_athena_workgroup.demo.force_destroy && aws_ecr_repository.page.force_delete
    error_message = "Seau, groupe Athena et registre de la page doivent pouvoir etre detruits."
  }
  assert {
    condition     = aws_athena_workgroup.demo.configuration[0].bytes_scanned_cutoff_per_query == 52428800
    error_message = "Le groupe Athena doit annuler toute requete lisant plus de 50 Mo."
  }
  assert {
    condition     = contains(tolist(aws_bedrockagentcore_agent_runtime.agent.request_header_configuration[0].request_header_allowlist), "X-Amzn-Bedrock-AgentCore-Runtime-Custom-Modele")
    error_message = "L'en-tete de choix du modele doit etre autorise jusqu'au conteneur."
  }
  assert {
    condition     = aws_glue_catalog_table.tables["resultats_clubs"].storage_descriptor[0].ser_de_info[0].parameters["field.delim"] == ";" && aws_glue_catalog_table.tables["matchs"].parameters["skip.header.line.count"] == "1"
    error_message = "Les CSV sont en point-virgule avec une ligne d'en-tete."
  }
  assert {
    condition     = one(aws_s3_bucket_lifecycle_configuration.donnees.rule).expiration[0].days == 7
    error_message = "Les resultats Athena doivent expirer au bout de 7 jours."
  }
}

run "phase2_avec_cognito" {
  command = plan

  variables {
    avec_cognito = true
  }

  assert {
    condition     = length(aws_cognito_user_pool.page) == 1 && length(aws_cognito_user_pool_client.page) == 1 && length(aws_cognito_user_pool_domain.page) == 1
    error_message = "Un pool, un client public et un domaine heberge sont attendus en phase 2."
  }
  assert {
    condition     = aws_cognito_user_pool.page[0].admin_create_user_config[0].allow_admin_create_user_only && !aws_cognito_user_pool_client.page[0].generate_secret
    error_message = "Comptes crees par l'administrateur, client public sans secret."
  }
  assert {
    condition     = length(aws_bedrockagentcore_agent_runtime.agent.authorizer_configuration) == 1 && aws_lambda_function.page.environment[0].variables["AGENTCORE_AUTH"] == "jeton"
    error_message = "Le runtime doit verifier le jeton Cognito et la page le relayer."
  }
  assert {
    condition     = length(aws_ssm_parameter.cognito) == 3
    error_message = "Les trois parametres Cognito doivent etre dans SSM pour /api/config."
  }
  assert {
    # La page lit le pool et le client dans SSM pour verifier les jetons :
    # sans ce prefixe elle relaierait un jeton sans le controler, et
    # /api/plafond resterait lisible par n'importe qui.
    condition     = aws_lambda_function.page.environment[0].variables["SSM_PREFIXE"] != ""
    error_message = "La page doit savoir ou lire la configuration Cognito."
  }
}
