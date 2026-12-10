# Fixture: the same file with the key read from the environment, which is what the remediation asks for.
import os

SIGNING_KEY = os.environ.get("SIGNING_KEY", "")
