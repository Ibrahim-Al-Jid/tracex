"""A greeting handler. The caller's value is used as text and nothing is read from disk. Framework-free."""


def route(path, methods=None):
    def register(function):
        return function
    return register


@route("/greet")
def greet(name):
    return "hello " + name
