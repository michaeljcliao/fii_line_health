from __future__ import annotations

from flask import Blueprint, jsonify

from ..sync_jobs import request_adjusted_sync
from .common import _ensure_this_machine

bp = Blueprint("sync", __name__)


@bp.post("/api/adjusted_sync/<machine_id>")
def api_adjusted_sync(machine_id: str):
    bad = _ensure_this_machine(machine_id)
    if bad:
        return bad
    return jsonify(request_adjusted_sync()), 202
