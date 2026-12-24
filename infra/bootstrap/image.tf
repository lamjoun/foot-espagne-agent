/**
 * Le registre qui accueille l'image de l'agent.
 *
 * Il est dans le bootstrap, et non avec le reste, pour une raison d'ordre :
 * l'image doit exister AVANT qu'on puisse creer l'agent qui la fait tourner.
 *
 * Rappel pour la construction de l'image : AgentCore attend de l'ARM64. Une
 * image construite sans le preciser part en AMD64 et echoue au demarrage,
 * avec un message qui ne dit pas pourquoi.
 */

resource "aws_ecr_repository" "agent" {
  name = "${var.projet}-agent"

  # Les images sont detruites avec le registre a la tranche 6.
  force_delete = true

  image_scanning_configuration {
    scan_on_push = true
  }

  # Une etiquette publiee ne doit plus changer : sinon on ne sait plus quelle
  # image tourne reellement.
  image_tag_mutability = "IMMUTABLE"

  encryption_configuration {
    encryption_type = "AES256"
  }
}

# Chaque construction laisse une image. Sans menage, on paierait le stockage
# de versions que personne ne redeploiera jamais.
resource "aws_ecr_lifecycle_policy" "agent" {
  repository = aws_ecr_repository.agent.name

  policy = jsonencode({
    rules = [
      {
        rulePriority = 1
        description  = "Ne garder que les 5 dernieres images"
        selection = {
          tagStatus   = "any"
          countType   = "imageCountMoreThan"
          countNumber = 5
        }
        action = { type = "expire" }
      },
    ]
  })
}
