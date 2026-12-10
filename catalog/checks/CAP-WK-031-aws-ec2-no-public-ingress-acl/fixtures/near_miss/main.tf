resource "aws_network_acl_rule" "web" {
  network_acl_id = "acl-00000000000000000"
  rule_number    = 110
  egress         = false
  protocol       = "tcp"
  rule_action    = "allow"
  cidr_block     = "0.0.0.0/0"
  from_port      = 443
  to_port        = 443
}
