# Fixture: the positive tree with the value read from the environment, which is what the remediation asks for.
import os

AWS_ACCESS_KEY_ID = os.environ.get("AWS_ACCESS_KEY_ID", "")
