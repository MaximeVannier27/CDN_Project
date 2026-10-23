from flask import Flask, send_from_directory

app = Flask(__name__)
FILES_DIR = "/data"

@app.route("/<path:filename>")
def get_file(filename):
    return send_from_directory(FILES_DIR, filename)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80, debug=False, use_reloader=True)