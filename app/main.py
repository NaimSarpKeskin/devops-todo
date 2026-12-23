"""A small to-do API with health, metrics and demo endpoints."""

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from itertools import count
from threading import Lock
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, StringConstraints

from app.logging_config import setup_logging

setup_logging()
logger = logging.getLogger("todo")

# --- Metrics ---------------------------------------------------------------
REQUESTS = Counter(
    "http_requests_total", "Number of HTTP requests", ["method", "path", "status"]
)
DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "path"],
    # Small buckets for normal requests, large ones for /demo/slow (0-5 s)
    buckets=(0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 4, 5, 7.5),
)
# Called by machines every few seconds; counting them would hide the real error rate
IGNORED_PATHS = {"/health", "/metrics"}
KNOWN_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
SLOW_REQUEST_SECONDS = 1.0


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once when the server starts."""
    name = os.getenv("STUDENT_NAME", "[NAME SURNAME]")
    student_id = os.getenv("STUDENT_ID", "[STUDENT ID]")
    logger.info(
        "To-do app started by %s (%s)", name, student_id,
        extra={"student_name": name, "student_id": student_id},
    )
    yield


app = FastAPI(title="To-do API", lifespan=lifespan)


@app.middleware("http")
async def observe_requests(request: Request, call_next):
    """Measure and log every request."""
    path = request.scope["path"]  # the path exactly as the server received it
    if path in IGNORED_PATHS:
        return await call_next(request)

    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # An unexpected bug: log it with the traceback and answer with a clean 500
        logger.exception("Unhandled exception")
        response = JSONResponse({"detail": "Internal server error"}, status_code=500)
    duration = time.perf_counter() - start

    # Use the template (/tasks/{task_id}), not the real URL (/tasks/17). Otherwise
    # every id would create a new time series in Prometheus.
    route = request.scope.get("route")
    template = getattr(route, "path", "unmatched")
    method = request.method if request.method in KNOWN_METHODS else "OTHER"
    REQUESTS.labels(method, template, str(response.status_code)).inc()
    DURATION.labels(method, template).observe(duration)

    if response.status_code >= 500:
        level = logging.ERROR
    elif response.status_code >= 400 or duration > SLOW_REQUEST_SECONDS:
        level = logging.WARNING
    else:
        level = logging.INFO
    logger.log(
        level, "%s %s -> %s", request.method, path, response.status_code,
        extra={
            "method": request.method,
            "path": path,
            "status": response.status_code,
            "duration_ms": round(duration * 1000, 2),
        },
    )
    return response


# --- To-do list (kept in memory, so it is empty again after a restart) -------
class NewTask(BaseModel):
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]


class Task(BaseModel):
    id: int
    title: str


tasks: dict[int, Task] = {}
next_id = count(1)
# FastAPI runs normal "def" endpoints in several threads, so access is locked
tasks_lock = Lock()


@app.get("/tasks")
def list_tasks() -> list[Task]:
    with tasks_lock:
        return list(tasks.values())


@app.post("/tasks", status_code=201)
def add_task(new_task: NewTask) -> Task:
    with tasks_lock:
        task = Task(id=next(next_id), title=new_task.title)
        tasks[task.id] = task
    logger.info("Task added", extra={"task_id": task.id})
    return task


@app.delete("/tasks/{task_id}", status_code=204)
def delete_task(task_id: int) -> None:
    with tasks_lock:
        deleted = tasks.pop(task_id, None)
    if deleted is None:
        raise HTTPException(status_code=404, detail="Task not found")
    logger.info("Task deleted", extra={"task_id": task_id})


# --- Operations --------------------------------------------------------------
@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


# --- Demo endpoints: safe, they never change any data ------------------------
def require_demo_enabled() -> None:
    if os.getenv("DEMO_ENABLED", "true").lower() != "true":
        raise HTTPException(status_code=404, detail="Not Found")


@app.get("/demo/error", dependencies=[Depends(require_demo_enabled)])
def demo_error() -> JSONResponse:
    logger.error("Demo error triggered on purpose")
    return JSONResponse({"detail": "Demo error"}, status_code=500)


@app.get("/demo/slow", dependencies=[Depends(require_demo_enabled)])
async def demo_slow(
    seconds: Annotated[float, Query(ge=0, le=5, allow_inf_nan=False)] = 2,
) -> dict[str, float]:
    # asyncio.sleep waits without blocking other requests
    await asyncio.sleep(seconds)
    return {"slept_seconds": seconds}
