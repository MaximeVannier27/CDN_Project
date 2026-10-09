from flask import Flask, send_from_directory
from werkzeug.exceptions import NotFound

app = Flask(__name__)

FILES_DIR = "/data"
DEFAULT_IMAGE = "error_default.jpg"

@app.route("/<path:filename>")
def get_file(filename):
    try:
        return send_from_directory(FILES_DIR, filename)
    except NotFound:
        return send_from_directory(FILES_DIR, DEFAULT_IMAGE)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80, debug=True, use_reloader=True)