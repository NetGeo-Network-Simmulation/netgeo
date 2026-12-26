# NetGeo in one container, built by ./netgeo.sh (build context = repository root).
#   app: the engine and the interface in one process, everything it saves is in /data
#   dev: Python and Node with every dependency; the source is mounted from the checkout at /src
FROM node:22.23.4-slim AS node

FROM node AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS python
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PATH="/opt/venv/bin:$PATH"
COPY backend/requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv && pip install --quiet -r /tmp/requirements.txt

FROM python AS app
COPY backend /opt/netgeo/backend
COPY config-gen /opt/netgeo/config-gen
COPY network /opt/netgeo/network
COPY packaging/launcher.py packaging/shell_contract.py packaging/sandbox_serve.py /opt/netgeo/packaging/
COPY --from=web /web/dist /opt/netgeo/frontend/dist
RUN useradd --uid 10001 --home-dir /data --create-home netgeo
USER netgeo
ENV HOME=/data
WORKDIR /opt/netgeo
VOLUME /data
EXPOSE 8090
CMD ["python", "packaging/sandbox_serve.py"]

FROM python AS dev
RUN apt-get update && apt-get install -y --no-install-recommends git curl ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && mkdir -p -m 777 /src/frontend/node_modules /data
ENV HOME=/data NPM_CONFIG_UPDATE_NOTIFIER=false
WORKDIR /src
