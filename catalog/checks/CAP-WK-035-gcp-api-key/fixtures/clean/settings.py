# Fixture: the same file with the value read from the environment, which is what the remediation asks for.
import os

GCP_API_KEY = os.environ.get("GCP_API_KEY", "")
