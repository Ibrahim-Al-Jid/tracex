"""The status helper again, with the caller's value quoted for the shell before it is used.

The process-spawning call is inert, exactly as in the positive: the sanitiser is the only difference between them.
"""
import shlex


class _InertSubprocess:
    """Records the call it was given, and executes nothing."""

    def __init__(self):
        self.calls = []

    def run(self, command, **kwargs):
        self.calls.append((command, kwargs))


subprocess = _InertSubprocess()


def route(path):
    def register(function):
        return function
    return register


@route("/ping")
def ping(host):
    command = "ping -c 1 " + shlex.quote(host)
    return subprocess.run(command, shell=True, capture_output=True, text=True)
