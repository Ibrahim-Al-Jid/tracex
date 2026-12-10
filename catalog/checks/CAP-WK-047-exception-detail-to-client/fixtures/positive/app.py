"""A report route that hands the client the exception's own message when the report cannot be built.

The response is inert: ``jsonify`` here only records the body it was given, so nothing is sent anywhere. Nothing here
answers a real request or opens a port.
"""


class _Recorder:
    """Holds what it was handed, and does nothing with it."""

    def __init__(self):
        self.calls = []


responses = _Recorder()


def jsonify(body):
    responses.calls.append(body)


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/report", methods=["GET"])
def report():
    try:
        return build_report()
    except Exception as exc:
        return jsonify({"error": str(exc)})
