"""A connectivity-testing stub for dashboard deployment"""

from flask import Flask, jsonify

app = Flask(__name__)


@app.get("/api/health")
def health():
    return jsonify({"ok": True})


@app.get("/api/machine/<machine_id>")
def machine(machine_id):
    return jsonify({
        "machine_id": machine_id,
        "top": {
            "segments": []
        }
    })


@app.get("/api/errors/<machine_id>")
def errors(machine_id):
    return jsonify({"errors": []})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=7001)