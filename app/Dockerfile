# syntax=docker/dockerfile:1.7

FROM python:3.12-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build
COPY requirements.txt .
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.txt \
    && /opt/venv/bin/pip uninstall -y setuptools wheel 2>/dev/null || true

FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH" \
    HOME="/tmp"

# Apply OS security patches, strip build-only setuptools/ensurepip and stale base-image SBOMs
# (eliminates CVE-2025-47273), and create high-UID non-root user (PSS restricted & CKV_K8S_40)
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* /usr/local/lib/python3.12/ensurepip \
    && (/usr/local/bin/python -m pip uninstall -y setuptools wheel || true) \
    && (find /usr /opt /var -iname '*setuptools*' -exec rm -rf {} + 2>/dev/null || true) \
    && (find /usr /var \( -iname '*.spdx*' -o -iname '*.cdx*' \) -exec rm -rf {} + 2>/dev/null || true) \
    && groupadd --gid 10001 appgroup \
    && useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --no-create-home appuser

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=10001:10001 src/ ./src/
COPY --chown=10001:10001 static/ ./static/

USER 10001:10001
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/livez', timeout=3)"]

CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8080", "--no-server-header"]
