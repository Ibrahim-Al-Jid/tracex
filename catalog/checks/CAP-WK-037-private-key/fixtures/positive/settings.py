# Fixture: a key shaped like a PEM private key, made up, allowlisted by value in .gitleaks.toml so the
# repository's own scan does not report it. The body is not a key and cannot be one. The finding must name
# this file and the rule and never the value, a prefix of it, or a decoded form.
SIGNING_KEY = """
-----BEGIN RSA PRIVATE KEY-----
MIIEowIBAAKCAQEAvX7kQ2mR9tB4nL8dS6fH1jW5yZ0cE3pGrT2uV7xN4aK9mQ6s
B1dF8hJ5lP0rW3yZ7cV2nM9kQ4tR8sD6fG1hJ5kL0pO3iU7yT2rE9wQ4aS8dF1gH
6jK0lZ3xC7vB9nM2pQ5sT8uW1yA4dG7jL0oR3tY6vB9nE2
-----END RSA PRIVATE KEY-----
"""
