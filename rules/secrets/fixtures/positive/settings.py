# Fixture: a value shaped like an AWS access key, on purpose, and allowlisted in .gitleaks.toml so the
# repository's own secret scan does not report it. The finding must name this file and the rule and never the value.
AWS_ACCESS_KEY_ID = "AKIAIOSFODNN7EXAMPLE"
