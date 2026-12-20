FROM python:3.13-slim AS portal
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp MPLCONFIGDIR=/tmp/matplotlib
COPY requirements.txt .
COPY launcher/dependencies.py launcher/dependencies.py
RUN python launcher/dependencies.py portal > /tmp/portal.txt \
    && python -m pip install --require-hashes --no-cache-dir -r /tmp/portal.txt && python -m pip check
COPY src/ src/
COPY frontend/ frontend/
COPY app/portal/ app/portal/
COPY desk/ desk/
COPY launcher/ launcher/
COPY reports/ reports/
COPY run_desktop.py studio_api.py ./
RUN mkdir -p service-data/desktop auth runs/selected && chown -R 10001:10001 service-data auth && chmod 0700 auth service-data/desktop
USER 10001:10001
ARG GIT_SHA=unknown
ARG BUILD_DATE=unknown
ENV GIT_SHA=${GIT_SHA} BUILD_DATE=${BUILD_DATE}
EXPOSE 8001
HEALTHCHECK --interval=5s --timeout=4s --start-period=30s --retries=6 CMD ["python", "-m", "launcher.health"]
ENTRYPOINT ["python", "run_desktop.py", "serve", "--container"]

FROM portal AS frozen
USER root
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --require-hashes --no-cache-dir -r requirements.txt && python -m pip check
USER 10001:10001
# No run is bundled. Standalone launches default to the simulator.

FROM portal AS simulator
ENV DESK_DEMO=1
