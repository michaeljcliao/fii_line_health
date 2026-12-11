import logging
from datetime import datetime
from urllib.parse import urljoin

import requests

from config import CONNECT_TIMEOUT, FILE_STATIONS, MACHINES, READ_TIMEOUT

logger = logging.getLogger(__name__)

# The star means every parameter after it must be passed by name
def proxy_request(machine_id, path, method="GET", *, 
                  params=None, body=None, read_timeout=READ_TIMEOUT):
    if machine_id not in MACHINES:
        logger.warning(f"Unknown machine_id: {machine_id}")
        return {"error": f"Unknown machine_id: {machine_id}", "valid": list(MACHINES)}, 404

    # Find the target URL for the request
    # if second argument starts with a slash, urljoin will strip the child path
    # from the first argument (base URL)
    target = urljoin(MACHINES[machine_id]["base_url"].rstrip("/") + "/", path.lstrip("/"))
    try:
        response = requests.request(method, target, params=params, json=body,
                                    timeout=(CONNECT_TIMEOUT, read_timeout))
    except requests.RequestException:
        logger.exception("Machine agent request failed for %s", machine_id)
        return {"error": "Machine agent unreachable", "machine_id": machine_id}, 502

    # this if block checks what the agent claims it sent, using the Content-Type header
    if "application/json" not in response.headers.get("Content-Type", "").lower():
        return {"error": "Non-JSON response from agent"}, response.status_code

    # tries to parse the response body
    try:
        return response.json(), response.status_code
    except ValueError:
        logger.warning("Invalid JSON from machine agent %s", machine_id)
        return {"error": "Invalid JSON from machine agent"}, 502

def _file_agent_url(machine_id: str, path: str) -> str:
    if machine_id not in MACHINES:
        raise ValueError(f"Unknown machine_id: {machine_id}")
    base = FILE_STATIONS[machine_id]["file_base_url"].rstrip("/")
    return f"{base}/{path.lstrip('/')}"

def _fetch_machine_day(machine_id: str, ymd: str) -> dict:
    """
    Fetch one machine's whole-day data
    """

    if machine_id not in MACHINES:
        raise ValueError(f"Unknown machine_id: {machine_id}")

    base_url = MACHINES[machine_id]["base_url"].rstrip("/") + "/"
    target_url = urljoin(base_url, f"/api/machine/{machine_id}")

    r = requests.get(
        target_url,
        params={"date": ymd},
        timeout=(CONNECT_TIMEOUT, READ_TIMEOUT)
    )
    r.raise_for_status() # 200 let the func continues, others raise HTTPError

    data = r.json()
    if not isinstance(data, dict):
        raise ValueError(f"Unexpected response for machine {machine_id} on {ymd}")
    return data

def _fetch_line_log_data(machine_id: str, 
                         start_dt: datetime, 
                         end_dt: datetime) -> dict:

    if machine_id not in MACHINES:
        raise ValueError(f"Unknown machine_id: {machine_id}")

    base_url = MACHINES[machine_id]["base_url"].rstrip("/") + "/"
    target_url = urljoin(base_url, f"/api/log_data/{machine_id}")

    r = requests.get(
        target_url,
        params={
            "start": start_dt.isoformat(timespec="seconds"),
            "end": end_dt.isoformat(timespec="seconds"),
        },
        timeout=(CONNECT_TIMEOUT, max(READ_TIMEOUT, 30.0)),
    )
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict):
        raise ValueError(f"Unexpected log response from {machine_id} between {start_dt} and {end_dt}")
    return data

def upload_station_file(machine_id, filename, content, mime_type):
    return requests.post(
        _file_agent_url(machine_id, "api/files/upload"),
        files={"file": (filename, content, mime_type)},
        timeout=(CONNECT_TIMEOUT, 300),
    )

def fetch_station_archive(machine_id):
    r = requests.get(
        _file_agent_url(machine_id, "api/export/archive"),
        timeout=(CONNECT_TIMEOUT, 300),
    )
    r.raise_for_status()

    # Error handling happens in the collect_station_exports() func

    return r