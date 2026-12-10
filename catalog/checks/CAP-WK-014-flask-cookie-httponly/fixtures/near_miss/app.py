from flask import Flask

app = Flask(__name__)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_HTTPONLY_PREVIEW"] = False
