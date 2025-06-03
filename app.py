from flask import Flask, jsonify, request, abort
import json
import os
from flask_cors import CORS
from src.legislator import legislator_app
from dotenv import load_dotenv
from config import get_config
from cls_data_to_mongo import main as cls_data_to_mongo
load_dotenv()

app = Flask(__name__)
config_class = get_config()
app.config.from_object(config_class)

CORS(app,
     origins=[
         "http://localhost:4200",
         "https://legislative-recall-frontend.netlify.app"
     ],
     methods=['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS'],
     allow_headers=['Content-Type', 'Authorization'],
     supports_credentials=True)

app.register_blueprint(legislator_app, url_prefix='/api/legislators')

@app.route('/')
def health_check():
    return jsonify({
        "status": "healthy",
        "message": "Legislative Recall Backend API is running",
        "endpoints": {
            "legislators": "/api/legislators",
            "legislator_detail": "/api/legislators/<name>",
            "recall_list": "/api/legislators/recall"
        }
    })

@app.route('/health')
def health():
    return jsonify({"status": "healthy"})

if __name__ == '__main__':
    app.run(debug=app.config['DEBUG'], port=5001)
