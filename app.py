from flask import Flask, jsonify, request, abort
import json
import os
from flask_cors import CORS
from src.legislator import legislator_app
from dotenv import load_dotenv
from config import get_config
from asseccerios import get_legislator_by_name
from cls_data_to_mongo import main as cls_data_to_mongo
load_dotenv()

app = Flask(__name__)
app.config.from_object(get_config())
CORS(app, origins=[
    "http://localhost:4200",
    "https://legislative-recall-frontend.netlify.app"
])

app.register_blueprint(legislator_app, url_prefix='/api/legislators')

@app.route('/api/import_crawler_data', methods=['POST'])
def import_crawler_data():
    result = import_to_mongo()
    return jsonify(result)

if __name__ == '__main__':
    app.run(debug=app.config['DEBUG'], port=5001)
