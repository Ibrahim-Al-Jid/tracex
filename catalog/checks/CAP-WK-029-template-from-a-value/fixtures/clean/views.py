from flask import render_template


def greet(name):
    return render_template("greeting.html", name=name)
