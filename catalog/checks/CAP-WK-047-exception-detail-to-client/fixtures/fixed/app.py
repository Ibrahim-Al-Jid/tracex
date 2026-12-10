"""The same route, with the detail logged and the client given the handler's own message.

It is quiet because nothing the client receives comes from the exception: the detail goes to the logger, and the body is a
literal. The response and the logger are inert, as in the positive.
"""


class _Recorder:
    """Holds what it was handed, and does nothing with it."""

    def __init__(self):
        self.calls = []


responses = _Recorder()
logged = _Recorder()


def jsonify(body):
    responses.calls.append(body)


def exception(message):
    logged.calls.append(message)


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/report", methods=["GET"])
def report():
    try:
        return build_report()
    except Exception as exc:
        exception("report failed: %s" % exc)
        return jsonify({"error": "the report could not be built"})
