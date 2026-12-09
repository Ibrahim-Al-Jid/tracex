import os
import subprocess


def list_dir(path):
    subprocess.run("ls " + path, shell=True, check=False)
    os.system("ls " + path)
