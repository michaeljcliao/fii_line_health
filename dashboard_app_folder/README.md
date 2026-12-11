# Factory dashboard backend

Use Python 3.10 or later. From this directory, install the dependencies.

```sh
python -m pip install -r requirements.txt
```

In one terminal, start the synthetic machine agent.

```sh
python demo_agent.py
```

In another terminal, start the dashboard.

```sh
python dashboard_app.py
```

Open http://127.0.0.1:5000/api/health or try the synthetic OEE response at
http://127.0.0.1:5000/api/line/oee?start_date=2026-01-01&granularity=shift_day.
The attached Python source came without the frontend. To use your existing UI,
place its `index.html` and any public assets in `static/`. Check that HTML and
JavaScript for internal URLs or production data before including them in a demo.

| File | Responsibility |
|---|---|
| `dashboard_app.py` | Flask application, static assets, and blueprint setup |
| `config.py` | Deployment settings loaded at process start |
| `agent_client.py` | HTTP calls to machine agents |
| `metrics/oee.py` | Line runtime, board matching, and OEE |
| `metrics/shifts.py` | Shift windows, yield allocation, and time aggregation |
| `routes/` | Machine APIs, OEE, uploads, and exports |
| `demo_config.json`, `demo_agent.py` | Local settings and synthetic data |

For an internal deployment, copy `demo_config.json` to a private directory
outside the project. Fill in your agent URLs, station names, runtime and yield
station IDs, bottleneck ID, shift boundaries, ideal throughput, and shift
deduction. Set `DASHBOARD_CONFIG` to the absolute path before starting the
process. For example:

```sh
DASHBOARD_CONFIG=/path/to/dashboard.private.json python dashboard_app.py
```

Existing API paths and the `dashboard_app:app` WSGI entry point are preserved.
The report-data API retains the legacy `screw2` JSON key for the bottleneck
series. Health and error responses omit internal URLs and raw exception details.
Station exports put each ZIP under its station ID so identical filenames from
different agents do not collide. The default listener binds to loopback and
debug mode is off. Keep any real deployment behind your existing access
controls. The station action routes can still call real agents when given an
internal configuration.
