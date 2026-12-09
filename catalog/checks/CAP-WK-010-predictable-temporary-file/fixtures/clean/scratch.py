import tempfile


def scratch_path():
    return tempfile.NamedTemporaryFile(prefix="tracex-", delete=False)
