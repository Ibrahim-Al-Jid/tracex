from setuptools import setup
from setuptools.command.install import install as _install


class Install(_install):
    """Wired from the build frontend, not from this file."""

    def run(self):
        super().run()


setup(name="x", version="1.0.0")
