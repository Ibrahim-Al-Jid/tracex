# Fixture: the same rule narrowed to one address, so AWS-0107 passes.
resource "aws_security_group" "narrow" {
  name = "narrow"

  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"]
  }
}
