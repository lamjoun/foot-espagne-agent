/**
 * L'agent : conteneur ARM64 sur AgentCore Runtime, un seul point d'entree
 * /invocations pour toutes les discussions.
 *
 * Le modele se choisit par l'en-tete X-Amzn-Bedrock-AgentCore-Runtime-Custom-
 * Modele, que request_header_configuration autorise a traverser jusqu'au
 * conteneur. Le serveur de l'agent n'accepte que les cles declarees dans
 * MODELES (api, bedrock), jamais un nom de modele.
 *
 * La cle LLM et le nom du modele API ne sont pas dans l'etat Terraform : le
 * conteneur les lit au demarrage dans SSM, sous /foot-espagne.
 */

resource "aws_iam_role" "agent" {
  name        = "${local.nom}-runtime"
  description = "Role d'execution du runtime AgentCore de l'agent."

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "AgentCoreRuntime"
        Effect = "Allow"
        Principal = {
          Service = "bedrock-agentcore.amazonaws.com"
        }
        Action = "sts:AssumeRole"
        Condition = {
          StringEquals = {
            "aws:SourceAccount" = local.compte
          }
          ArnLike = {
            "aws:SourceArn" = "arn:${local.partition}:bedrock-agentcore:${local.region}:${local.compte}:*"
          }
        }
      },
    ]
  })
}

resource "aws_iam_role_policy" "agent" {
  name = "acces"
  role = aws_iam_role.agent.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "TelechargerLImage"
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Sid    = "LireLeRegistreAgent"
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchGetImage",
        ]
        Resource = [data.aws_ecr_repository.agent.arn]
      },
      {
        # AgentCore cree lui-meme ses groupes /aws/bedrock-agentcore/runtimes/...
        # (hors etat Terraform) : le role doit pouvoir y ecrire.
        Sid    = "JournauxAgentCore"
        Effect = "Allow"
        Action = [
          "logs:CreateLogGroup",
          "logs:CreateLogStream",
          "logs:PutLogEvents",
          "logs:DescribeLogStreams",
        ]
        Resource = [
          "arn:${local.partition}:logs:${local.region}:${local.compte}:log-group:/aws/bedrock-agentcore/runtimes/*",
          "arn:${local.partition}:logs:${local.region}:${local.compte}:log-group:/aws/bedrock-agentcore/runtimes/*:*",
        ]
      },
      # La cle est un SecureString chiffre par la cle geree aws/ssm. Sa
      # politique de cle autorise deja les principaux du compte via SSM :
      # aucun droit kms:Decrypt supplementaire n'est necessaire, et une
      # politique IAM ne peut pas designer cette cle par son alias.
      #
      # Ce commentaire tenait dans un objet vide, que jsonencode rendait par
      # « {} » : IAM refuse alors toute la politique, avec un laconique
      # « Syntax errors in policy ». Ni terraform validate ni les tests
      # simules ne le voient, puisque le HCL, lui, est correct.
      {
        Sid    = "LireLesSecretsSSM"
        Effect = "Allow"
        Action = ["ssm:GetParameter"]
        Resource = [
          "arn:${local.partition}:ssm:${local.region}:${local.compte}:parameter${local.prefixe_ssm}/cle-api",
          "arn:${local.partition}:ssm:${local.region}:${local.compte}:parameter${local.prefixe_ssm}/modele-api",
        ]
      },
      {
        Sid    = "LancerLesRequetesAthena"
        Effect = "Allow"
        Action = [
          "athena:StartQueryExecution",
          "athena:GetQueryExecution",
          "athena:GetQueryResults",
          "athena:StopQueryExecution",
          "athena:GetWorkGroup",
        ]
        Resource = [aws_athena_workgroup.demo.arn]
      },
      {
        Sid    = "LireLeCatalogueGlue"
        Effect = "Allow"
        Action = [
          "glue:GetDatabase",
          "glue:GetTable",
          "glue:GetTables",
          "glue:GetPartitions",
        ]
        Resource = [
          "arn:${local.partition}:glue:${local.region}:${local.compte}:catalog",
          "arn:${local.partition}:glue:${local.region}:${local.compte}:database/${aws_glue_catalog_database.foot.name}",
          "arn:${local.partition}:glue:${local.region}:${local.compte}:table/${aws_glue_catalog_database.foot.name}/*",
        ]
      },
      {
        # Lecture seule sur les donnees : aucune ecriture ni suppression dans
        # tables/, meme si le filtre SQL de l'agent etait contourne (ecart E4).
        Sid      = "LireLesDonneesEtGererLesResultats"
        Effect   = "Allow"
        Action   = ["s3:ListBucket", "s3:GetBucketLocation"]
        Resource = [aws_s3_bucket.donnees.arn]
      },
      {
        Sid      = "LireLesTables"
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = ["${aws_s3_bucket.donnees.arn}/tables/*"]
      },
      {
        Sid      = "LireEtEcrireLesResultats"
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = ["${aws_s3_bucket.donnees.arn}/athena-resultats/*"]
      },
      {
        # Chemin Bedrock (repli) : le profil UE et le modele dans les regions
        # de destination. Non teste tant qu'AWS n'ouvre pas Bedrock au compte.
        Sid    = "AppelerClaudeSurBedrock"
        Effect = "Allow"
        Action = [
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream",
        ]
        Resource = [
          "arn:${local.partition}:bedrock:${local.region}:${local.compte}:inference-profile/eu.anthropic.claude-haiku-5-5",
          "arn:${local.partition}:bedrock:*::foundation-model/anthropic.claude-haiku-5-5",
        ]
      },
    ]
  })
}

resource "aws_bedrockagentcore_agent_runtime" "agent" {
  agent_runtime_name = "foot_espagne_agent"
  description        = "Agent de questions sur le championnat d'Espagne 2025-26."
  role_arn           = aws_iam_role.agent.arn

  agent_runtime_artifact {
    container_configuration {
      container_uri = "${data.aws_ecr_repository.agent.repository_url}:${var.version_image}"
    }
  }

  network_configuration {
    network_mode = "PUBLIC"
  }

  # L'agent expose le protocole AG-UI, parle par la page (CopilotKit).
  protocol_configuration {
    server_protocol = "AGUI"
  }

  # Seul en-tete personnalise admis : la cle du modele (api ou bedrock).
  request_header_configuration {
    request_header_allowlist = [
      "X-Amzn-Bedrock-AgentCore-Runtime-Custom-Modele",
    ]
  }

  environment_variables = {
    # Region explicite pour boto3 (SSM et Athena), sans dependre du defaut.
    AWS_REGION            = local.region
    MOTEUR                = "athena"
    ATHENA_BASE           = aws_glue_catalog_database.foot.name
    ATHENA_GROUPE_TRAVAIL = aws_athena_workgroup.demo.name
    SSM_PREFIXE           = local.prefixe_ssm
    MODELE_BEDROCK        = var.modele_bedrock
    # Q6 : meme delai que la page et l'ADK (20 minutes sans activite).
    DISCUSSION_INACTIVITE = "1200"
  }

  lifecycle_configuration {
    idle_runtime_session_timeout = 1200
    max_lifetime                 = 28800
  }

  # Phase 2 : AgentCore verifie lui-meme le jeton Cognito.
  dynamic "authorizer_configuration" {
    for_each = var.avec_cognito ? [1] : []

    content {
      custom_jwt_authorizer {
        # allowed_clients n'est pas facultatif : AgentCore refuse un
        # autoriseur JWT sans au moins un client, une audience, un scope ou
        # une revendication (constate le 25/12/2026). Le nommer ferait
        # dependre le runtime du client Cognito, qui declare l'URL de la
        # page, qui depend de la Lambda - laquelle ne connait plus l'ARN du
        # runtime depuis qu'il passe par SSM. La boucle est donc ouverte.
        discovery_url   = "https://cognito-idp.${local.region}.amazonaws.com/${aws_cognito_user_pool.page[0].id}/.well-known/openid-configuration"
        allowed_clients = [aws_cognito_user_pool_client.page[0].id]
      }
    }
  }

  depends_on = [aws_iam_role_policy.agent]
}

# L'adresse du runtime, lue par la page a l'execution plutot que posee dans
# son environnement : c'est ce detour qui ouvre le cycle decrit plus haut.
# Rien de secret, l'appel reste signe ou porteur d'un jeton.
resource "aws_ssm_parameter" "agentcore_arn" {
  name        = "${local.prefixe_ssm}/agentcore-arn"
  description = "ARN du runtime AgentCore, lu par la page a chaque demarrage."
  type        = "String"
  value       = aws_bedrockagentcore_agent_runtime.agent.agent_runtime_arn
}

# Pas de point d'entree a nous : la page passe par DEFAULT.
#
# AgentCore cree lui-meme un point d'entree « DEFAULT » qui suit toujours la
# derniere version du runtime, et qu'on ne peut ni creer, ni modifier, ni
# supprimer. Nous en avions declare un second, epinglant la version - ce qui
# obligeait AWS a le republier a chaque image. Mesure du 25/12/2026 sur un
# deploiement de 13 min 30 : le runtime mettait 3 min 39, puis le point
# d'entree 3 min 37 **de plus**, pour aboutir exactement a ce que DEFAULT
# faisait tout seul. Soit 27 % du temps total, en pure attente.
#
# Ce qu'on perd : la maitrise explicite de la version qui sert le trafic.
# Pour une demonstration a une seule version vivante, ca ne coute rien. Le
# jour ou il faudrait deux versions en parallele (une de recette, une en
# service), il faudra revenir a un point d'entree nomme - c'est d'ailleurs
# l'usage prevu par AWS pour la production.
locals {
  # DEFAULT n'etant pas une ressource, son ARN se construit a la main.
  point_entree_defaut = "${aws_bedrockagentcore_agent_runtime.agent.agent_runtime_arn}/runtime-endpoint/DEFAULT"
}
