# The shared clean tree for Terraform: a bucket encrypted with a customer-managed KMS key and closed to the public, and a
# security group that takes HTTPS from the corporate range only, so every Terraform check must find nothing. The key is
# customer-managed rather than the AES256 default because Trivy's AVD-AWS-0132 fires on the default at HIGH, and a clean
# tree that trips a check no capability is registered for turns a completed run into a partial one.

variable "vpc_id" {
  description = "The VPC the fixture's security group belongs to."
  type        = string
  default     = "vpc-00000000000000000"
}

terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

resource "aws_s3_bucket" "assets" {
  bucket = "tracex-clean-fixture-assets"
}

resource "aws_kms_key" "assets" {
  description             = "The key the fixture's bucket is encrypted with."
  deletion_window_in_days = 7
  enable_key_rotation     = true
}

resource "aws_kms_alias" "assets" {
  name          = "alias/tracex-clean-fixture-assets"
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

resource "aws_s3_bucket_public_access_block" "assets" {
  bucket                  = aws_s3_bucket.assets.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_versioning" "assets" {
  bucket = aws_s3_bucket.assets.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_acl" "assets" {
  bucket = aws_s3_bucket.assets.id
  acl    = "private"
}

resource "aws_security_group" "web" {
  name        = "tracex-clean-fixture-web"
  description = "HTTPS from the corporate range only"
  vpc_id      = var.vpc_id

  ingress {
    description = "HTTPS from the corporate range"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"]
  }

  egress {
    description = "HTTPS to the corporate range"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"]
  }
}
