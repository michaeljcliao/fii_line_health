from __future__ import annotations

import io
import zipfile
from datetime import datetime
from pathlib import PureWindowsPath
from typing import Tuple

from flask import Blueprint, jsonify, request, send_file

from ..config import EXPORT_DIR, THIS_MACHINE_ID, UPLOAD_DIR

bp = Blueprint("files", __name__)

@bp.post("/api/files/upload")
def api_upload_file():
    uploaded = request.files.get("file")
    if uploaded is None or not uploaded.filename:
        return jsonify({"error": "No file supplied"}), 400

    filename = uploaded.filename
    if PureWindowsPath(filename).name != filename or filename in {".", ".."} or ":" in filename:
        return jsonify({"error": "Invalid filename"}), 400
    destination = UPLOAD_DIR / filename
    if destination.resolve().parent != UPLOAD_DIR or destination.is_symlink():
        return jsonify({"error": "Invalid filename"}), 400
    # uploaded comes from Flask’s request.files and is a Werkzeug FileStorage object
    uploaded.save(destination)

    return jsonify({
        "ok": True,
        "machine_id": THIS_MACHINE_ID,
        "filename": filename,
        "path": str(destination),
    })

def build_export_archive() -> Tuple[io.BytesIO, str]:
    """Zip this station's export directory and return the archive and filename."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{THIS_MACHINE_ID}_export_{timestamp}.zip"
    archive = io.BytesIO()

    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zip_file:
        for path in sorted(EXPORT_DIR.rglob("*")): # rglob search recursively
            if path.is_file():
                zip_file.write(path, arcname=path.relative_to(EXPORT_DIR))

    archive.seek(0)
    return archive, filename

@bp.get("/api/export/archive")
def api_export_archive():
    archive, filename = build_export_archive()
    return send_file(
        archive,
        mimetype="application/zip",
        as_attachment=True,
        download_name=filename,
    )