"""A write that is meant to be reachable without a session: the sign-in route itself.

It accepts POST and carries no guard, and it has to: the caller is not signed in yet, which is the whole point of the
request. The handler's name is what says so, and the record states that this is a convention the rule reads rather than a
proof it makes.
"""


def post(path):
    def register(function):
        return function
    return register


@post("/login")
def login():
    return start_session(request.form["email"], request.form["password"])
