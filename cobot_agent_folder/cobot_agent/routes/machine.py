from __future__ import annotations

from flask import Blueprint, jsonify, request

from ..runtime import machine_snapshot
from .common import _ensure_this_machine

bp = Blueprint("machine", __name__)


@bp.get("/api/machine/<machine_id>")
def api_machine(machine_id: str):
    bad = _ensure_this_machine(machine_id)
    if bad:
        return bad
    return jsonify(machine_snapshot(
        machine_id, request.args.get("date", "").strip(), request.args.get("hours", "24")
    ))
