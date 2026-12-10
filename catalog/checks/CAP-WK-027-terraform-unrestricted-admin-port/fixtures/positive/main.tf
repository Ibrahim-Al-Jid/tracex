# Fixture: a security group that admits SSH from any address. Trivy bundled check AWS-0107 fails on the ingress rule.
resource "aws_security_group" "open" {
  name = "open"

  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}
