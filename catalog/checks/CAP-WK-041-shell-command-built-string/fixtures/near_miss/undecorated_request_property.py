"""A plain function that reads a request property and builds the same command, with no route decorator.

The read is the same shape the positive's parameter has, and the sink is the same sink; what this function lacks is the
route decorator that makes a function a handler, so it is not a source and the flow is not reported. It is the evidence
for the handler-only rule. The request object is a stand-in that answers with a fixed value and reaches nothing, and the
sink is inert: it records the call and starts nothing.
"""


class _InertArgs:
    """A stand-in for the query arguments: a fixed answer, and nothing behind it."""

    def get(self, name, default=None):
        return "example.test"


class _InertRequest:
    """A stand-in for a request object. Nothing it holds reaches a network, a file or a process."""

    args = _InertArgs()


class _InertSubprocess:
    """Records the call it was given, and executes nothing."""

    def __init__(self):
        self.calls = []

    def run(self, command, **kwargs):
        self.calls.append((command, kwargs))


request = _InertRequest()
subprocess = _InertSubprocess()


def ping():
    command = "ping -c 1 " + request.args.get("host", "")
    return subprocess.run(command, shell=True, capture_output=True, text=True)
