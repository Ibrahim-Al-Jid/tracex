resource "aws_security_group" "web" {
  name        = "web-public"
  description = "HTTPS from anywhere, which is what a public site needs"
  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}
