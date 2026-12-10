# Fixture: the same bucket with a private ACL, so AWS-0092 passes.
resource "aws_s3_bucket" "private" {
  bucket = "tracex-fixture-private"
  acl    = "private"
}
