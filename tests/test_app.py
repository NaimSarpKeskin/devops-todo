"""Tests for the API, its metrics and its logs. Run with: pytest"""

import asyncio
import contextlib
import io
import json
import time

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from app import main
from app.logging_config import setup_logging


@pytest.fixture
def log_output():
    """Connect the log handler to a buffer that the tests can read.

    pytest's capsys does not work here: it swaps its stream between fixture
    setup and the test, while a log handler keeps the stream it started with.
    """
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        setup_logging()
    return buffer


@pytest.fixture
def client(log_output, monkeypatch):
    """A started app with an empty list."""
    monkeypatch.setenv("STUDENT_NAME", "Test Student")
    monkeypatch.setenv("STUDENT_ID", "12345")
    monkeypatch.setenv("DEMO_ENABLED", "true")
    main.tasks.clear()
    with TestClient(main.app) as test_client:
        yield test_client


def read_logs(log_output) -> list[dict]:
    """Return and clear the logs so far. Fails if any line is not valid JSON."""
    lines = log_output.getvalue().splitlines()
    log_output.seek(0)
    log_output.truncate()
    return [json.loads(line) for line in lines]


def request_count(method: str, path: str, status: str) -> float:
    labels = {"method": method, "path": path, "status": status}
    return REGISTRY.get_sample_value("http_requests_total", labels) or 0


# --- To-do list ---
def test_add_list_and_delete(client):
    assert client.get("/tasks").json() == []

    created = client.post("/tasks", json={"title": "  Buy milk  "})
    assert created.status_code == 201
    task = created.json()
    assert task == {"id": task["id"], "title": "Buy milk"}
    assert client.get("/tasks").json() == [task]

    deleted = client.delete(f"/tasks/{task['id']}")
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get("/tasks").json() == []


@pytest.mark.parametrize("body", [{}, {"title": ""}, {"title": "   "}, {"title": "x" * 201}])
def test_invalid_title_is_rejected(client, body):
    assert client.post("/tasks", json=body).status_code == 422
    assert client.get("/tasks").json() == []


def test_title_of_200_characters_is_accepted(client):
    assert client.post("/tasks", json={"title": "x" * 200}).status_code == 201


def test_delete_unknown_task_returns_404(client):
    assert client.delete("/tasks/999999").status_code == 404


# --- Health and metrics ---
def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_metrics_content(client):
    client.get("/tasks")
    client.delete("/tasks/999999")
    client.get("/does-not-exist")
    client.get("/health")
    response = client.get("/metrics")
    text = response.text

    assert response.headers["content-type"].startswith("text/plain")
    assert 'http_requests_total{method="GET",path="/tasks",status="200"}' in text
    assert 'http_requests_total{method="DELETE",path="/tasks/{task_id}",status="404"}' in text
    assert 'http_requests_total{method="GET",path="unmatched",status="404"}' in text
    assert 'http_request_duration_seconds_bucket{le="5.0",method="GET",path="/tasks"}' in text
    # Real ids and machine traffic must not appear as labels
    assert "/tasks/999999" not in text
    assert 'path="/health"' not in text
    assert 'path="/metrics"' not in text


# --- Demo endpoints ---
def test_demo_error_is_controlled_and_counted(client, log_output):
    before = request_count("GET", "/demo/error", "500")
    read_logs(log_output)  # drop earlier logs
    response = client.get("/demo/error")
    assert response.status_code == 500
    assert response.json() == {"detail": "Demo error"}
    assert request_count("GET", "/demo/error", "500") == before + 1
    assert [log["level"] for log in read_logs(log_output) if log["logger"] == "todo"] == ["error", "error"]


def test_demo_slow_waits(client):
    start = time.perf_counter()
    response = client.get("/demo/slow?seconds=0.2")
    assert response.status_code == 200
    assert time.perf_counter() - start >= 0.19


@pytest.mark.parametrize("seconds", ["-1", "5.1", "nan", "inf", "abc"])
def test_demo_slow_rejects_bad_values(client, seconds):
    assert client.get(f"/demo/slow?seconds={seconds}").status_code == 422


def test_demo_slow_accepts_the_limits(client, monkeypatch):
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(main.asyncio, "sleep", fake_sleep)
    # Call the endpoint function directly: no real 5 second wait
    asyncio.run(main.demo_slow(5))
    assert slept == [5]
    assert client.get("/demo/slow?seconds=0").status_code == 200


def test_demo_can_be_disabled(client, monkeypatch):
    monkeypatch.setenv("DEMO_ENABLED", "false")
    assert client.get("/demo/error").status_code == 404
    assert client.get("/demo/slow?seconds=0").status_code == 404
    assert client.get("/demo/slow?seconds=99").status_code == 404


# --- Logs ---
def test_startup_log_contains_student(client, log_output):
    log = next(log for log in read_logs(log_output) if "started" in log["message"])
    assert log["message"] == "To-do app started by Test Student (12345)"
    assert log["level"] == "info"
    assert log["student_name"] == "Test Student"
    assert log["student_id"] == "12345"


def test_request_log_levels_and_fields(client, log_output, monkeypatch):
    read_logs(log_output)  # drop earlier logs
    client.get("/tasks")
    client.get("/does-not-exist")
    client.get("/demo/error")
    monkeypatch.setattr(main, "SLOW_REQUEST_SECONDS", 0.01)
    client.get("/demo/slow?seconds=0.05")
    client.get("/health")
    client.get("/metrics")

    logs = [log for log in read_logs(log_output) if "status" in log]
    assert [(log["path"], log["status"], log["level"]) for log in logs] == [
        ("/tasks", 200, "info"),
        ("/does-not-exist", 404, "warning"),
        ("/demo/error", 500, "error"),
        ("/demo/slow", 200, "warning"),
    ]
    for log in logs:
        assert {"timestamp", "logger", "message", "method", "duration_ms"} <= log.keys()
        assert log["timestamp"].endswith("+00:00")


def test_user_input_cannot_break_a_log_line(client, log_output):
    read_logs(log_output)  # drop earlier logs
    client.get('/evil%0A{"level":"error"}%22')
    logs = [log for log in read_logs(log_output) if log["logger"] == "todo"]
    assert len(logs) == 1
    assert logs[0]["level"] == "warning"
    assert logs[0]["path"] == '/evil\n{"level":"error"}"'


def test_unhandled_exception_is_counted_and_logged(client, log_output, monkeypatch):
    class BrokenLock:
        def __enter__(self):
            raise RuntimeError("something broke")

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(main, "tasks_lock", BrokenLock())
    before = request_count("GET", "/tasks", "500")
    read_logs(log_output)  # drop earlier logs
    response = client.get("/tasks")

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error"}
    assert request_count("GET", "/tasks", "500") == before + 1
    logs = [log for log in read_logs(log_output) if log["logger"] == "todo"]
    assert [log["level"] for log in logs] == ["error", "error"]
    assert "RuntimeError: something broke" in logs[0]["exception"]
