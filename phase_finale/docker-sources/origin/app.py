"""
Fait tourner le serveur origin avec gestion d'erreurs dans deux cas :
1. Fichier introuvable
2. Erreur interne dans le serveur origin (ce message permet de savoir que c'est l'origin qui a crash et non le surrogate)
"""
from flask import Flask, send_from_directory, Response, abort

app = Flask(__name__)
FILES_DIR = "/data"
DEFAULT_IMAGE = "error_default.jpg"


def error_response(status, reason):
    resp = Response(f"{status} | {reason}\n", status=status, mimetype="text/plain")
    resp.headers["X-Error-Reason"] = reason
    return resp


@app.errorhandler(404)
def not_found(e):
    resp = send_from_directory(FILES_DIR, DEFAULT_IMAGE)
    resp.status_code = 404
    resp.headers["X-Error-Reason"] = "File not found on origin"
    return resp


@app.errorhandler(500)
def server_error(e):
    return error_response(500, "Origin internal error")


@app.route("/<path:filename>")
def get_file(filename):
    if filename.endswith(".tmp"):      # fichiers en cours d'écriture par DB_update.py
        abort(404)
    return send_from_directory(FILES_DIR, filename)
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80, threaded=True, debug=False, use_reloader=False)