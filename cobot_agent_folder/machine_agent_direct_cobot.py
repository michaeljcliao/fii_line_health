from cobot_agent.config import HTTP_HOST, HTTP_PORT, prepare_file_directories
from cobot_agent.routes import errors, files, logs, machine, sync, shadow
from cobot_agent.sync_jobs import start_sync_workers
from flask import Flask

def create_app():
    prepare_file_directories()
    app = Flask(__name__)
    for group in (machine, logs, sync, files, errors, shadow):
        app.register_blueprint(group.bp)
    return app

app = create_app()

if __name__ == "__main__":
    start_sync_workers()
    app.run(host=HTTP_HOST,
            port=HTTP_PORT,
            debug= False,
            use_reloader=False,
            threaded=True)