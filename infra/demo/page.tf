/**
 * La page : Next.js en sortie autonome, derriere le Lambda Web Adapter, sur
 * une URL de fonction en reponse streamee (RESPONSE_STREAM).
 *
 * Phase 1, sans Cognito : l'URL est ouverte (authorization_type = NONE) pour
 * qu'un navigateur puisse l'utiliser, mais elle n'est publiee nulle part et
 * trois garde-fous la bordent :
 *   - le plafond de 50 questions par jour, compte dans S3 (lib/plafond.ts) ;
 *   - la concurrence reservee a 2 executions (reserved_concurrent_executions) ;
 *   - la liste fermee des modeles (MODELES_PAGE = api,bedrock), chacun
 *     n'etant qu'un chemin connu de l'agent.
 * Phase 2 (var.avec_cognito) : l'URL reste joignable, mais l'agent refuse les
 * appels sans jeton Cognito (authorizer JWT sur le runtime) ; la page relaie
 * le Bearer de l'utilisateur (AGENTCORE_AUTH=jeton) et lit la configuration
 * Cognito dans SSM (/api/config).
 */

resource "aws_cloudwatch_log_group" "page" {
  name              = "/aws/lambda/${local.nom}-page"
  retention_in_days = 7
}

resource "aws_iam_role" "page" {
  name        = "${local.nom}-page"
  description = "Role d'execution de la Lambda de la page (Next.js)."

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "LambdaPage"
        Effect    = "Allow"
        Action    = "sts:AssumeRole"
        Principal = { Service = "lambda.amazonaws.com" }
      },
    ]
  })
}

resource "aws_iam_role_policy" "page" {
  name = "acces"
  role = aws_iam_role.page.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "JournaliserLaPage"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = ["${aws_cloudwatch_log_group.page.arn}:*"]
      },
      {
        # Phase 1 : la Lambda signe ses appels a AgentCore (SigV4) avec son
        # role. Phase 2 : le jeton Cognito de l'utilisateur prend le relais.
        # Les deux ARN sont exiges par l'API (runtime et point d'entree).
        Sid    = "InvoquerLAgent"
        Effect = "Allow"
        Action = ["bedrock-agentcore:InvokeAgentRuntime"]
        Resource = [
          aws_bedrockagentcore_agent_runtime.agent.agent_runtime_arn,
          aws_bedrockagentcore_agent_runtime_endpoint.agent.agent_runtime_endpoint_arn,
        ]
      },
      {
        # ListBucket est necessaire pour qu'un compteur encore absent reponde
        # 404 (et non 403) : c'est ainsi que lib/plafond.ts part de zero.
        Sid      = "LireLeCompteur"
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = [aws_s3_bucket.donnees.arn]
      },
      {
        Sid      = "IncrementerLeCompteur"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = ["${aws_s3_bucket.donnees.arn}/compteur/*"]
      },
      {
        # Phase 2 : la page lit dans SSM l'identifiant du pool, du client et
        # l'adresse du domaine. En phase 1 les parametres n'existent pas :
        # /api/config repond simplement { "cognito": null }.
        Sid      = "LireLaConfigurationCognito"
        Effect   = "Allow"
        Action   = ["ssm:GetParameter"]
        Resource = [for suffixe in local.cognito_parametres : "arn:${local.partition}:ssm:${local.region}:${local.compte}:parameter${local.prefixe_ssm}/page-cognito-${suffixe}"]
      },
    ]
  })
}

resource "aws_lambda_function" "page" {
  function_name = "${local.nom}-page"
  description   = "Page de discussion (Next.js) de l'agent foot-espagne."
  role          = aws_iam_role.page.arn
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.page.repository_url}:${var.version_image}"
  architectures = ["arm64"]
  memory_size   = 1024
  # Une question passe par AgentCore puis Athena : la meme marge que l'agent.
  timeout = 120

  # Garde-fou de facture en phase 1 (URL ouverte) : au plus deux pages
  # repondent en meme temps. L'URL de fonction ne publie rien d'autre.
  reserved_concurrent_executions = 2

  environment {
    variables = {
      # La page ne connait que l'ARN du runtime et le nom du point d'entree ;
      # le modele choisi a l'ecran voyage dans un en-tete (request header
      # allowlist cote AgentCore), jamais dans l'URL.
      AGENTCORE_ARN              = aws_bedrockagentcore_agent_runtime.agent.agent_runtime_arn
      AGENTCORE_QUALIFIER        = aws_bedrockagentcore_agent_runtime_endpoint.agent.name
      AGENTCORE_AUTH             = var.avec_cognito ? "jeton" : "sigv4"
      MOTEUR                     = "athena"
      MODELES_PAGE               = "api,bedrock"
      MODELES_INDISPONIBLES      = var.modeles_indisponibles
      PLAFOND_QUESTIONS_PAR_JOUR = "50"
      BUCKET_COMPTEUR            = aws_s3_bucket.donnees.id
      SSM_PREFIXE                = local.prefixe_ssm
      # Sans ce mode, le Lambda Web Adapter bufferise la reponse et le flux
      # SSE de CopilotKit arrive d'un bloc au lieu de s'egrener.
      AWS_LWA_INVOKE_MODE           = "response_stream"
      COPILOTKIT_TELEMETRY_DISABLED = "true"
      NEXT_TELEMETRY_DISABLED       = "1"
      DO_NOT_TRACK                  = "1"
    }
  }

  depends_on = [aws_iam_role_policy.page]
}

# URL de la page, en flux (le Lambda Web Adapter relaie la reponse SSE de la
# page a travers la reponse streamee de Lambda).
resource "aws_lambda_function_url" "page" {
  function_name      = aws_lambda_function.page.function_name
  authorization_type = "NONE"
  invoke_mode        = "RESPONSE_STREAM"
}

# Une URL de fonction publique exige lambda:InvokeFunctionUrl avec
# FunctionUrlAuthType NONE. La permission lambda:InvokeFunction est ajoutee
# elle aussi, comme le demande AWS pour les URL de fonction.
resource "aws_lambda_permission" "page_url" {
  statement_id           = "url-publique-page"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.page.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}

resource "aws_lambda_permission" "page_url_invoke" {
  statement_id             = "url-publique-page-invocation"
  action                   = "lambda:InvokeFunction"
  function_name            = aws_lambda_function.page.function_name
  principal                = "*"
  function_url_auth_type   = "NONE"
  invoked_via_function_url = true
}
