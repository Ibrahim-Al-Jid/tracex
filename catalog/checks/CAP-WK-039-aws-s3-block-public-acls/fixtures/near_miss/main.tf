# The bucket is encrypted with a customer-managed key so this tree trips only the check it is a fixture for:
# Trivy's AVD-AWS-0132 fires on a bucket without one, and no capability here is registered for that check, so
# an unencrypted bucket would turn the run partial for a reason the fixture is not about.
resource "aws_s3_bucket" "assets" {
  bucket = "tracex-public-fixture"
}

resource "aws_s3_bucket_public_access_block" "assets" {
  bucket                  = aws_s3_bucket.assets.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = false
  restrict_public_buckets = true
}

resource "aws_kms_key" "assets" {
  description             = "The key the fixture's bucket is encrypted with."
  deletion_window_in_days = 7
  enable_key_rotation     = true
}

resource "aws_kms_alias" "assets" {
  name          = "alias/tracex-fixture-assets"
  target_key_id = aws_kms_key.assets.key_id
}

resource "aws_s3_bucket_server_side_encryption_configuration" "assets" {
  bucket = aws_s3_bucket.assets.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm     = "aws:kms"
      kms_master_key_id = aws_kms_key.assets.arn
    }
  }
}
