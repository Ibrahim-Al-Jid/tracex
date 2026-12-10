# Fixture: the same file with the value read from the environment, which is what the remediation asks for.
import os

GITHUB_FINE_TOKEN = os.environ.get("GITHUB_FINE_TOKEN", "")
