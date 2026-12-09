from flask import render_template_string


def greet(name):
    return render_template_string("<p>Hello " + name + "</p>")
