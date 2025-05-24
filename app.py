from flask import Flask, jsonify, request, abort
import json
import os
from flask_cors import CORS
from src.legislator import legislator_app
from dotenv import load_dotenv


app = Flask(__name__)
CORS(app, origins=[
    "http://localhost:4200",
    "https://legislative-recall-frontend.netlify.app"
])

load_dotenv()

app.register_blueprint(legislator_app, url_prefix='/api/legislators')

if __name__ == '__main__':
    app.run(debug=True, port=5001)
