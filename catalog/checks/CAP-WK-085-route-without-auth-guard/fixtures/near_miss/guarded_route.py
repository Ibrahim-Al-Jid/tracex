"""A state-changing route guarded the other way round: both checks called in the body, not by a decorator.

``require_login()`` refuses an anonymous caller at the top of the handler and ``check_permission()`` decides whether this
caller may change these settings, which is how a framework without decorator support writes the same two guards. The
route is guarded, so neither concept reports it.
"""

class _App:
    """A router stand-in: it registers nothing and returns the handler unchanged."""

    def route(self, path, methods=None):
        def register(function):
            return function
        return register

    post = put = patch = delete = route


app = _App()


def require_login():
    return None


def check_permission(name):
    return True


@app.route("/settings", methods=["PATCH"])
def update_settings():
    require_login()
    check_permission("settings:write")
    return save_settings(request.form)
