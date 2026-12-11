from flask import Blueprint, jsonify, request

from agent_client import proxy_request
from config import CYCLE_TIME_IDS, MACHINES

bp = Blueprint("machines", __name__)

def _proxy_get(machine_id, path, **options):
    payload, status = proxy_request(machine_id, path, params=dict(request.args),  **options)
    # turns the python data into a flask response with JSON Body
    return jsonify(payload), status 

def _proxy_post(machine_id, path):
    payload, status = proxy_request(
        machine_id, path, "POST", 
        params=dict(request.args), body=request.get_json(silent=True)
    )
    return jsonify(payload), status

@bp.get("/api/machine/<machine_id>")
def api_machine(machine_id: str):
    return _proxy_get(machine_id, f"/api/machine/{machine_id}")

@bp.post("/api/adjusted_sync/<machine_id>")
def api_adjusted_sync(machine_id: str):
    return _proxy_post(machine_id, f"/api/adjusted_sync/{machine_id}")

@bp.get("/api/cycle_time/<machine_id>")
def api_cycle_time(machine_id: str):
    """Proxy cycle and gap timing for instrumented stations."""
    if machine_id not in CYCLE_TIME_IDS:
        return jsonify({"error": "CT logs unavailable for this machine"}), 404
    return _proxy_get(machine_id, f"/api/cycle_time/{machine_id}", read_timeout=30.0)


@bp.get("/api/errors/<machine_id>")
def api_errors(machine_id: str):
    return _proxy_get(machine_id, f"/api/errors/{machine_id}")


@bp.get("/api/errors/<machine_id>/detail")
def api_errors_detail(machine_id: str):
    return _proxy_get(machine_id, f"/api/errors/{machine_id}/detail")

@bp.post("/api/refresh/<machine_id>")
def api_refresh(machine_id: str):
    if machine_id not in MACHINES:
        return jsonify({"error": f"Unknown machine_id: {machine_id}", "valid": list(MACHINES.keys())}), 404

    if not MACHINES[machine_id].get("supports_refresh", False):
        return jsonify({
            "ok": True,
            "status": "skipped",
            "reason": "no refresh needed for runtimeandyield agents",
            "machine_id": machine_id,
        }), 200

    return _proxy_post(machine_id, f"/api/refresh/{machine_id}")

@bp.get("/api/health")
def health():
    # Returns the dashboard’s configured machines and their refresh settings
    # It reads MACHINES directly and makes no calls to the machine agents
    return jsonify({
        "ok": True,
        "machines": {
            k: {
                "machine_name": v["machine_name"],
                "support_refresh": bool(v.get("supports_refresh")),
            } for k, v in MACHINES.items()
        }
    })