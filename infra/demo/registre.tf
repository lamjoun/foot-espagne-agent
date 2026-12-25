/**
 * Les registres d'images.
 *
 * Celui de l'agent (foot-espagne-agent) est dans le socle : l'image doit
 * exister avant de creer le runtime. Celui de la page est ici, avec le reste
 * de l'application, et disparait avec elle.
 */

data "aws_ecr_repository" "agent" {
  name = "foot-espagne-agent"
}

resource "aws_ecr_repository" "page" {
  name = "${local.nom}-page"

  # Les images partent avec le registre a la suppression de l'application.
  force_delete = true

  image_scanning_configuration {
    scan_on_push = true
  }

  # Une etiquette publiee ne doit plus changer : on sait quelle image tourne.
  image_tag_mutability = "IMMUTABLE"

  encryption_configuration {
    encryption_type = "AES256"
  }
}

# Chaque construction laisse une image : on ne garde que les 5 dernieres.
resource "aws_ecr_lifecycle_policy" "page" {
  repository = aws_ecr_repository.page.name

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
