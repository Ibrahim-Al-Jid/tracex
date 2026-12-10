resource "aws_s3_bucket" "assets" {
  bucket = "tracex-public-fixture"
  acl    = "public-read"
}
