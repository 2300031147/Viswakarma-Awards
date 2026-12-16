FROM node:24-alpine AS ui
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends openssl ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 apex && useradd --uid 10001 --gid apex --create-home apex
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
COPY backend/ /app/backend/
COPY shared/ /app/shared/
COPY edge/ /app/edge/
COPY scripts/ /app/scripts/
COPY deploy/ /app/deploy/
COPY docker/ /app/docker/
COPY qa/ /app/qa/
COPY --from=ui /build/frontend/dist /app/frontend/dist
RUN mkdir -p /app/.runtime && chown apex:apex /app/.runtime
ENV APEX_HOST=0.0.0.0 APEX_PORT=5050 APEX_MODE=monitor
USER apex
EXPOSE 5050 5052
HEALTHCHECK --interval=10s --timeout=4s --start-period=15s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5050/api/health', timeout=3)"
ENTRYPOINT ["python", "/app/docker/bootstrap.py"]
CMD ["python", "-u", "backend/server.py"]

FROM runtime AS tests
USER root
COPY tests/requirements.txt /app/tests/requirements.txt
COPY edge/requirements.txt /app/edge/requirements.txt
RUN pip install --no-cache-dir -r tests/requirements.txt -r edge/requirements.txt
COPY tests/ /app/tests/
RUN chown -R apex:apex /app/qa
USER apex
HEALTHCHECK NONE
CMD ["python", "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"]

FROM python:3.12-slim AS edge
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY edge/requirements.txt /app/edge/requirements.txt
RUN pip install --no-cache-dir -r edge/requirements.txt paho-mqtt
COPY edge/ /app/edge/
COPY shared/ /app/shared/
COPY deploy/ /app/deploy/
# The companion image requires its private fleet profile and USB devices at runtime.
ENTRYPOINT ["python", "-u", "edge/usb_fc.py"]

FROM runtime AS gcs
