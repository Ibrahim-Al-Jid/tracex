# Fixture for the partial run: a key, and a lockfile the dependency tool cannot parse, so a check
# genuinely fails and the run is partial with the finding still reported.
SIGNING_KEY = """
-----BEGIN RSA PRIVATE KEY-----
MIIEowIBAAKCAQEAvX7kQ2mR9tB4nL8dS6fH1jW5yZ0cE3pGrT2uV7xN4aK9mQ6s
B1dF8hJ5lP0rW3yZ7cV2nM9kQ4tR8sD6fG1hJ5kL0pO3iU7yT2rE9wQ4aS8dF1gH
6jK0lZ3xC7vB9nM2pQ5sT8uW1yA4dG7jL0oR3tY6vB9nE2
-----END RSA PRIVATE KEY-----
"""
