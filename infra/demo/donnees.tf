/**
 * Les donnees et le moteur SQL : seau S3, catalogue Glue, groupe Athena.
 *
 * Les 5 CSV sont produits par donnees/convertir.py (separateur point-virgule,
 * en-tete sur la premiere ligne, booleens en true/false pour LazySimpleSerDe). Ils sont ranges dans un dossier par table,
 * que Glue declare en table externe ; Athena les lit directement, sans
 * chargement. Les resultats de requetes partent dans un dossier a part, efface
 * au bout de quelques jours.
 */

resource "aws_s3_bucket" "donnees" {
  bucket = "${local.nom}-donnees-${local.compte}"

  # La suppression de l'application detruit le seau et tout son contenu.
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "donnees" {
  bucket = aws_s3_bucket.donnees.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Les resultats d'Athena sont des copies : quelques jours suffisent, et cela
# evite de payer pour des fichiers que plus personne ne relit.
resource "aws_s3_bucket_lifecycle_configuration" "donnees" {
  bucket = aws_s3_bucket.donnees.id

  rule {
    id     = "resultats-athena"
    status = "Enabled"

    filter {
      prefix = "athena-resultats/"
    }

    expiration {
      days = 7
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

locals {
  tables = jsondecode(file("${path.module}/tables.json"))
}

# Les fichiers de donnees, avant Glue et Athena qui les lisent.
resource "aws_s3_object" "tables" {
  for_each = local.tables

  bucket       = aws_s3_bucket.donnees.id
  key          = "tables/${each.key}/${each.key}.csv"
  source       = "${path.module}/../../data/tables/${each.key}.csv"
  source_hash  = filemd5("${path.module}/../../data/tables/${each.key}.csv")
  content_type = "text/csv"
}

resource "aws_glue_catalog_database" "foot" {
  name        = "foot_espagne_agent"
  description = "Championnat d'Espagne 2025-26 : 5 tables issues du fichier source."
}

resource "aws_glue_catalog_table" "tables" {
  for_each = local.tables

  name          = each.key
  database_name = aws_glue_catalog_database.foot.name
  table_type    = "EXTERNAL_TABLE"

  parameters = {
    EXTERNAL                 = "TRUE"
    classification           = "csv"
    "skip.header.line.count" = "1"
  }

  storage_descriptor {
    location = "s3://${aws_s3_bucket.donnees.id}/tables/${each.key}/"

    input_format  = "org.apache.hadoop.mapred.TextInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"

    # Le lecteur par defaut d'Athena (LazySimpleSerDe) comprend les dates ISO
    # et les nombres vides ; OpenCSV, non. D'ou le point-virgule de Q3, qui
    # evite d'avoir a citer les noms de stade contenant une virgule.
    ser_de_info {
      name                  = "lazy-simple"
      serialization_library = "org.apache.hadoop.hive.serde2.lazy.LazySimpleSerDe"

      parameters = {
        "field.delim" = ";"
      }
    }

    dynamic "columns" {
      for_each = each.value.colonnes
      content {
        name = columns.value[0]
        type = columns.value[1]
      }
    }
  }
}

resource "aws_athena_workgroup" "demo" {
  name = local.nom

  # Le groupe part avec l'application, meme s'il reste des executions.
  force_destroy = true

  configuration {
    enforce_workgroup_configuration    = true
    publish_cloudwatch_metrics_enabled = false

    # Garde-fou de cout (Q7) : 50 Mo lus au plus par requete, sinon Athena
    # l'annule. Les 5 tables font environ 0,6 Mo.
    bytes_scanned_cutoff_per_query = 52428800

    result_configuration {
      output_location = "s3://${aws_s3_bucket.donnees.id}/athena-resultats/"
    }
  }
}
