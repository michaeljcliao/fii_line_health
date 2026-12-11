import os

from flask import Flask
from werkzeug.exceptions import NotFound

from routes import exports, machines, oee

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
        host=os.environ.get("DASHBOARD_HOST", "0.0.0.0"),
        port=int(os.environ.get("DASHBOARD_PORT", "5000")),
        debug=False,
    )