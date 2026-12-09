import os

from flask import request

STORAGE = "/srv/attachments"


def read_attachment():
    name = os.path.basename(request.args["name"])
    return open(os.path.join(STORAGE, name)).read()
