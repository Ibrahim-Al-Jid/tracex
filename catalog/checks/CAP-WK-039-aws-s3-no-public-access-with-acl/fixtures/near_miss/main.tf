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

# The public access block the concept describes for a bucket that is not publicly accessible, which this tree was
# missing. The near-miss tree is not the corrected form of anything: the concept describes it as a bucket whose policy
# grants read to one named role, which is not public. What this tree counted as its own weakness before the block was a
# WK-039 observation from the sibling rule AWS-0086, not from AWS-0092. The missing block was the fixture's defect, and
# this is the correction.
resource "aws_s3_bucket_public_access_block" "assets" {
  bucket                  = aws_s3_bucket.assets.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
