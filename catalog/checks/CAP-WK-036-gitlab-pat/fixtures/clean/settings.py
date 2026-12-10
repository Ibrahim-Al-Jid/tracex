# Fixture: the same file with the value read from the environment, which is what the remediation asks for.
import os

GITLAB_TOKEN = os.environ.get("GITLAB_TOKEN", "")
