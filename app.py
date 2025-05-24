from flask import Flask, jsonify, request, abort
import json
import os
from flask_cors import CORS
from src.legislator import legislator_app
from dotenv import load_dotenv
from config import get_config

load_dotenv()

app = Flask(__name__)
app.config.from_object(get_config())
CORS(app, origins=[
    "http://localhost:4200",
    "https://legislative-recall-frontend.netlify.app"
])

app.register_blueprint(legislator_app, url_prefix='/api/legislators')

if __name__ == '__main__':
    app.run(debug=app.config['DEBUG'], port=5001)
