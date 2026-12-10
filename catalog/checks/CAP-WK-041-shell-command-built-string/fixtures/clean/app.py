"""A greeting helper. The caller's value is used as text and nothing is run. Framework-free."""


def route(path):
    def register(function):
        return function
    return register


@route("/greet")
def greet(name):
    return "hello " + name
