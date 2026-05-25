FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Taipei

WORKDIR /app

# install.sh needs: curl (fetch), ca-certs (HTTPS), git, xz-utils (Node tarball),
# gettext-base (envsubst for entrypoint), procps (ps/top — useful when Hermes
# spawns MCP subprocesses we want to inspect).
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates gettext-base git xz-utils procps \
    && rm -rf /var/lib/apt/lists/*

# Hermes installer writes binaries/state to /root/.hermes; the layout reported by
# the installer is "Data: /root/.hermes (unchanged)" — hardcoded, not overridable.
# Our compose mounts hermes_news_data:/root/.hermes for persistence, which would
# shadow whatever the installer put there. Solution: snapshot /root/.hermes after
# install into /opt/hermes-defaults; entrypoint copies it back when the volume is
# empty on first start, then leaves it alone on subsequent boots.
RUN curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh | bash \
    && cp -a /root/.hermes /opt/hermes-defaults

# MCP server deps
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY mcp_server.py /app/mcp_server.py
COPY hermes_usage_sync.py /app/hermes_usage_sync.py
COPY config/config.yaml.tpl /opt/config.yaml.tpl
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

CMD ["/entrypoint.sh"]
