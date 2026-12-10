# Fixture: the positive tree with the credential taken out of the tree and read from the environment instead, which
# is the correction: the rule must stay quiet on it.
import os

PAYMENTS_API_KEY = os.environ["PAYMENTS_API_KEY"]
