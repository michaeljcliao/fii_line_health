import os

from flask import Flask
from werkzeug.exceptions import NotFound

from routes import exports, machines, oee
from config import DASHBOARD_HOST, DASHBOARD_PORT

def create_app():
    app = Flask(__name__, 
                static_folder="static", 
                static_url_path="")
    # A blueprint groups related Flask routes so they can live in their own Python module
    # app.get becomes bp.get
    for blueprint in (machines.bp, oee.bp, exports.bp):
        app.register_blueprint(blueprint)

    @app.get("/")
    def root():
        try:
            return app.send_static_file("index.html")
        except NotFound:
            return ("Dashboard API is running. Add the dashboard frontend to static/index.html. "
                    '<a href="/api/health">API health</a>.')
    
    return app


app = create_app()

if __name__ == "__main__":
    app.run(
        host=DASHBOARD_HOST,
        port=DASHBOARD_PORT,
        debug=False,
    )