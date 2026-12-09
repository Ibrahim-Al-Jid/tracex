# Fixture: a value shaped like an AWS access key, made up, and allowlisted by path in .gitleaks.toml so the
# repository's own scan does not report it. It is not the AWS documentation example key: gitleaks' default config
# allowlists that one, and a fixture the scanner ignores would prove nothing. The finding must name this file and
# the rule and never the value.
AWS_ACCESS_KEY_ID = "AKIAQZ7X4LMN2PQRSTUV"
