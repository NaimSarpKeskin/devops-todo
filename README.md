# To-Do App: a small DevOps project

**Student:** Naim Sarp Keskin (20232022909)

A FastAPI to-do list that is packaged with Docker, delivered by GitHub Actions and observed with Prometheus, Loki and Grafana.

| Purpose | Tool | Files |
|---|---|---|
| Packaging | Docker, Docker Compose | `Dockerfile`, `docker-compose.yml` |
| CI/CD | GitHub Actions | `.github/workflows/ci.yml` |
| Monitoring | Prometheus, Grafana | `monitoring/prometheus/`, `monitoring/grafana/` |
| Logging | Loki, with Alloy as collector | `monitoring/loki/`, `monitoring/alloy/` |

All commands below are for PowerShell, run from the project folder.

## 1. Start

You need Docker Desktop, running. Python is not needed.

```powershell
docker compose up -d --build
docker compose ps
```

All 5 services must be `Up`, and `todo-app` must be `(healthy)`. The first start downloads the images, and Loki needs up to a minute to become ready.

| Page | Address |
|---|---|
| API documentation (try the endpoints here) | http://localhost:8000/docs |
| Grafana (user `admin`, password `admin`) | http://localhost:3000/d/todo-app |
| Prometheus alert | http://localhost:9090/alerts |
| Prometheus target | http://localhost:9090/targets |
| Alloy | http://localhost:12345 |

The ports are open only to this computer. To use another Grafana password, copy `.env.example` to `.env` and change it **before the first start**.

## 2. Test

Unit tests:

```powershell
docker build --target test -t todo-app:test .
docker run --rm todo-app:test
```

Endpoints by hand:

```powershell
Invoke-RestMethod http://localhost:8000/health
Invoke-RestMethod http://localhost:8000/tasks -Method Post -ContentType 'application/json' -Body '{"title":"Buy milk"}'
Invoke-RestMethod http://localhost:8000/tasks
Invoke-RestMethod http://localhost:8000/tasks/1 -Method Delete
```

| Endpoint | What it does |
|---|---|
| `GET /tasks`, `POST /tasks`, `DELETE /tasks/{id}` | List, add, delete |
| `GET /health`, `GET /metrics` | Health check, Prometheus metrics |
| `GET /demo/error` | Returns a controlled HTTP 500 and writes an error log |
| `GET /demo/slow?seconds=2` | Answers slowly (0 to 5 seconds) and writes a warning log if it takes over 1 second |

The demo endpoints change no data. Set `DEMO_ENABLED: "false"` in `docker-compose.yml` to switch them off.
Tasks are kept in memory, so the list is empty after a restart.

## 3. Generate traffic and fire the alert

```powershell
# Normal traffic for 60 seconds
powershell -ExecutionPolicy Bypass -File .\scripts\generate-traffic.ps1

# Many errors: HighErrorRate becomes pending, then firing, in about a minute
powershell -ExecutionPolicy Bypass -File .\scripts\generate-traffic.ps1 -Seconds 150 -ErrorPercent 30
```

The alert goes back to inactive about a minute after the errors stop.

## 4. Search the logs

Grafana > Explore > data source **Loki** > **Code**, then one of these LogQL queries:

| Goal | Query |
|---|---|
| All logs | `{service="todo-app"}` |
| Only errors (also `warning`, `info`) | `{service="todo-app", level="error"}` |
| Startup log with name and ID | `{service="todo-app"} \|= "started by"` |
| Failed requests | `{service="todo-app"} \| json \| status >= 500` |
| Slow requests | `{service="todo-app"} \| json \| duration_ms > 1000` |
| Log lines per level | `sum by (level) (count_over_time({service="todo-app"}[5m]))` |

If you copy from this file as plain text, write `|` instead of `\|`.

## 5. CI/CD

Every push to `main` runs three jobs. Each one starts only if the previous one succeeded.

1. **Build and test**: builds the test image, runs pytest, checks the Compose and Prometheus files.
2. **Package**: builds the runtime image and pushes it to `ghcr.io/<owner>/<repo>:<commit>`.
3. **Smoke test**: pulls that image, starts it, calls `/health`, and only then tags it `latest`.

Pull requests run only job 1. No secret has to be created: the workflow uses GitHub's temporary `GITHUB_TOKEN`.

Run the image published by CI instead of a local build (owner and repository in lowercase):

```powershell
$env:APP_IMAGE = "ghcr.io/<owner>/<repo>:latest"
docker compose pull todo-app
docker compose up -d --no-build
```

If the package is private, first run `docker login ghcr.io` with a GitHub token that has `read:packages`.

## 6. Stop

```powershell
docker compose down       # stop, keep metrics and logs
docker compose down -v    # stop and delete all stored data
```

## Troubleshooting

| Problem | Solution |
|---|---|
| `error during connect` / `cannot find the file specified` | Start Docker Desktop and wait until it is running |
| `port is already allocated` | Close the other program that uses port 3000, 3100, 8000, 9090 or 12345 |
| `Are you trying to mount a directory onto a file` | A config file is missing. Run `docker compose down`, restore the file, start again |
| No logs in Grafana | Wait a minute after the start, send traffic, then check `docker compose logs alloy` |
