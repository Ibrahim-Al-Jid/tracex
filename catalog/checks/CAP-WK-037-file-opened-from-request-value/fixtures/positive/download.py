from flask import request


def read_attachment():
    return open(request.args["path"]).read()
