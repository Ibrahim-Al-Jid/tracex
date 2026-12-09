from jinja2 import Environment


def environment():
    return Environment(autoescape=False, loader=None)
