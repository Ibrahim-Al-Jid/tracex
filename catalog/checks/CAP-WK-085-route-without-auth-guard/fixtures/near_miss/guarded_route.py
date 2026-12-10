"""A state-changing route guarded the other way round: authentication called in the body, not by a decorator.

``require_login()`` refuses an anonymous caller at the top of the handler, which is how a framework without decorator
support writes the same guard. The route is guarded, so neither concept reports it.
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


@app.route("/settings", methods=["PATCH"])
def update_settings():
    require_login()
    return save_settings(request.form)
