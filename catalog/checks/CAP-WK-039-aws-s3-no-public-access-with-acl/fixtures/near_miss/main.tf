# The bucket is encrypted with a customer-managed key so this tree trips only the check it is a fixture for:
# Trivy's AVD-AWS-0132 fires on a bucket without one, and no capability here is registered for that check, so
# an unencrypted bucket would turn the run partial for a reason the fixture is not about.
resource "aws_s3_bucket" "assets" {
  bucket = "tracex-public-fixture"
  acl    = "private"
}

resource "aws_s3_bucket_policy" "assets" {
  bucket = aws_s3_bucket.assets.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { AWS = "arn:aws:iam::000000000000:role/assets-reader" }
      Action    = ["s3:GetObject"]
      Resource  = "arn:aws:s3:::tracex-public-fixture/*"
    }]
  })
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
