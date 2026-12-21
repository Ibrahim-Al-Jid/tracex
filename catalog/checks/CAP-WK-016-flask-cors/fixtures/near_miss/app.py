from flask_cors import CORS
from flask import Flask
app = Flask(__name__)
options = {"origins": "*", "supports_credentials": True}
CORS(app, **options)
