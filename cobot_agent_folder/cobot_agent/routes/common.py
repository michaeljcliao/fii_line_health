from __future__ import annotations

from flask import jsonify

from ..config import THIS_MACHINE_ID


def _ensure_this_machine(machine_id: str):
    if machine_id != THIS_MACHINE_ID:
        return jsonify({"error": "wrong agent for machine_id", "expected": THIS_MACHINE_ID, "got": machine_id}), 404
    return None
