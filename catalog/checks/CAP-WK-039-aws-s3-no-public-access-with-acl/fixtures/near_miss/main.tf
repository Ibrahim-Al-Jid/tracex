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
