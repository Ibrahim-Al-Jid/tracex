"""A plain function that takes a value and builds the same command with it, with no route decorator.

Nothing calls it and nothing registers it: it is the evidence for the handler-only rule. The checker treats a handler
as a handler because of its route decorator, so this function is not a source and the flow below is not reported. The
sink is inert, as in every fixture: it records the call and starts nothing.
"""


class _InertSubprocess:
    """Records the call it was given, and executes nothing."""

    def __init__(self):
        self.calls = []

    def run(self, command, **kwargs):
        self.calls.append((command, kwargs))


subprocess = _InertSubprocess()


def ping(host):
    command = "ping -c 1 " + host
    return subprocess.run(command, shell=True, capture_output=True, text=True)
