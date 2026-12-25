/**
 * La page : Next.js en sortie autonome, derriere le Lambda Web Adapter, sur
 * une URL de fonction en reponse streamee (RESPONSE_STREAM).
 *
 * Phase 1, sans Cognito : l'URL est ouverte (authorization_type = NONE) pour
 * qu'un navigateur puisse l'utiliser, mais elle n'est publiee nulle part et
 * trois garde-fous la bordent :
 *   - le plafond de 50 questions par jour, compte dans S3 (lib/plafond.ts) ;
 *   - la concurrence reservee (var.concurrence_page, 10 par defaut) ;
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
        # Ecrit en clair, sans referencer le runtime : la policy precede la
        # Lambda (depends_on), qui precede son URL, que le client Cognito
        # declare, et que le runtime doit nommer - citer l'ARN ici refermait
        # la boucle. AgentCore ajoute un suffixe a notre nom, d'ou le joker ;
        # il ne couvre que nos propres runtimes, dans notre compte.
        Resource = [
          "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.compte}:runtime/foot_espagne_agent-*",
          "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.compte}:runtime/foot_espagne_agent-*/runtime-endpoint/*",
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
        Sid    = "LireLaConfigurationCognito"
        Effect = "Allow"
        Action = ["ssm:GetParameter"]
        Resource = concat(
          [for suffixe in local.cognito_parametres : "arn:${local.partition}:ssm:${local.region}:${local.compte}:parameter${local.prefixe_ssm}/page-cognito-${suffixe}"],
          # L'adresse du runtime, que la page ne recoit plus par son
          # environnement : sans ce droit, elle croirait l'agent local.
          ["arn:${local.partition}:ssm:${local.region}:${local.compte}:parameter${local.prefixe_ssm}/agentcore-arn"],
        )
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

  # Garde-fou de facture en phase 1 (URL ouverte), corrige le 25/12/2026
  # apres essai dans un navigateur : cette fonction ne sert pas que des
  # questions, elle sert aussi les fichiers statiques de Next (une vingtaine
  # de morceaux de JavaScript par chargement, une invocation chacun). A deux
  # executions simultanees, un seul visiteur recevait 48 reponses « 429 Too
  # Many Requests » et la page ne s'animait pas. Le vrai garde-fou de la
  # depense reste le plafond de questions par jour : un fichier statique
  # coute quelques millisecondes et ne touche ni le modele ni Athena.
  reserved_concurrent_executions = var.concurrence_page

  environment {
    variables = {
      # La page ne connait que l'ARN du runtime et le nom du point d'entree ;
      # le modele choisi a l'ecran voyage dans un en-tete (request header
      # allowlist cote AgentCore), jamais dans l'URL.
      # L'ARN du runtime est dans SSM, pas ici : le poser dans
      # l'environnement rendrait la Lambda dependante du runtime, qui doit
      # nommer le client Cognito, lequel declare l'URL de cette meme
      # Lambda. Terraform refusait le cycle, a juste titre.
      # DEFAULT suit toujours la derniere version du runtime : aucun point
      # d'entree a nous, donc aucune republication a attendre (voir agent.tf).
      AGENTCORE_QUALIFIER = "DEFAULT"
      AGENTCORE_AUTH      = var.avec_cognito ? "jeton" : "sigv4"
      # La configuration Cognito n'est pas ici mais dans SSM, lue a
      # l'execution : la poser dans l'environnement ferait dependre la
      # Lambda du client Cognito, qui declare l'adresse de retour,
      # c'est-a-dire l'URL de la Lambda - un cycle que Terraform refuse, a
      # juste titre (constate le 25/12/2026). SSM_PREFIXE suffit : la page
      # verifie le jeton a chaque appel avec ce qu'elle y trouve.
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
# FunctionUrlAuthType NONE. Et celle-la seulement : une seconde permission
# lambda:InvokeFunction avait ete ajoutee ici, dans l'idee qu'AWS l'exigeait
# aussi. L'API la refuse — « FunctionUrlAuthType is only supported for
# lambda:InvokeFunctionUrl action » — et elle ne servait a rien : l'appel
# passe par l'URL, donc par InvokeFunctionUrl, jamais par InvokeFunction.
resource "aws_lambda_permission" "page_url" {
  statement_id           = "url-publique-page"
  action                 = "lambda:InvokeFunctionUrl"
  function_name          = aws_lambda_function.page.function_name
  principal              = "*"
  function_url_auth_type = "NONE"
}
