# Fixture: a value shaped like a GCP API key (the AIza prefix and 35 characters), made up, allowlisted by value in
# .gitleaks.toml so the repository's own scan does not report it. The finding must name this file and the rule and
# never the value, a prefix of it, or a decoded form.
GCP_API_KEY = "AIzaSyC4mQ7xR2tB9vL5nD8sF1hJ6wY3zA0pGrT"
