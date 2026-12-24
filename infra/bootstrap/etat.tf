/**
 * Le seau qui accueille l'etat Terraform du reste du projet.
 *
 * L'etat decrit l'infrastructure et peut contenir des valeurs sensibles : il
 * est donc chiffre, ferme a tout acces public, et versionne — une erreur de
 * manipulation se repare en reprenant la version precedente.
 *
 * Le verrouillage ne demande plus de table : depuis Terraform 1.11, le seau
 * suffit (`use_lockfile`), ce qui fait une ressource de moins a creer, a
 * surveiller et a detruire.
 */

resource "random_id" "suffixe" {
  byte_length = 4
}

resource "aws_s3_bucket" "etat" {
  # Les noms de seau sont uniques sur tout AWS : d'ou le suffixe.
  bucket = "${var.projet}-etat-${random_id.suffixe.hex}"

  # La tranche 6 detruit tout. Sans ceci, un seau non vide refuserait de
  # partir et laisserait une ressource orpheline.
  force_destroy = true
}

resource "aws_s3_bucket_versioning" "etat" {
  bucket = aws_s3_bucket.etat.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "etat" {
  bucket = aws_s3_bucket.etat.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_public_access_block" "etat" {
  bucket = aws_s3_bucket.etat.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Les anciennes versions ne servent qu'au depannage : on ne les garde pas
# indefiniment, elles seraient facturees pour rien.
resource "aws_s3_bucket_lifecycle_configuration" "etat" {
  bucket     = aws_s3_bucket.etat.id
  depends_on = [aws_s3_bucket_versioning.etat]

  rule {
    id     = "oublier-les-anciennes-versions"
    status = "Enabled"

    filter {}

    noncurrent_version_expiration {
      noncurrent_days = 30
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}
