# --- base: Python and the app's own dependencies ---
FROM python:3.14.11-slim-trixie AS base
WORKDIR /srv
# No .pyc files; print logs immediately instead of buffering them
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# Requirements are copied first so Docker can cache the slow install step
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore -r requirements.txt
COPY app/ app/

# --- test: adds pytest and the tests, never shipped ---
FROM base AS test
COPY requirements-dev.txt pytest.ini ./
RUN pip install --no-cache-dir --disable-pip-version-check --root-user-action=ignore -r requirements-dev.txt
COPY tests/ tests/
CMD ["pytest", "-v", "-p", "no:cacheprovider"]

# --- runtime: the final image that is pushed and deployed ---
FROM base AS runtime
# Run as a normal user, not as root
RUN useradd --system --uid 10001 --no-create-home appuser
USER appuser
EXPOSE 8000
# The slim image has no curl, so Python calls /health
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
