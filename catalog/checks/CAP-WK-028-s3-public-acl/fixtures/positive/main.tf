# Fixture: a bucket with a public-read ACL. Trivy bundled check AWS-0092 fails on the acl line.
resource "aws_s3_bucket" "public" {
  bucket = "tracex-fixture-public"
  acl    = "public-read"
}
