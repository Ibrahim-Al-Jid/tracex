"""A greeting handler. The caller's value is used as text and no response is built. Framework-free."""


def route(path):
    def register(function):
        return function
    return register


@route("/greet")
def greet(name):
    return "hello " + name
