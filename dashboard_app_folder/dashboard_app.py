import os

from flask import Flask, render_template
from werkzeug.exceptions import NotFound

from routes import exports, machines, oee

def create_app():
    app = Flask(__name__)

    for blueprint in (machines.bp, oee.bp, exports.bp):
        app.register_blueprint(blueprint)

    @app.get("/")
    def root():
        # since template/ and static/ is flask's default
        return render_template("index.html")
    
    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("DASHBOARD_HOST", "0.0.0.0"),
        port=int(os.environ.get("DASHBOARD_PORT", "5000")),
        debug=False,
    )