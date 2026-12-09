import subprocess


def list_dir(path):
    subprocess.run(["ls", path], check=False)
