# LiteLLM spend dashboard: MCP server over HTTP by default; any CLI command works, e.g.
#   docker run --rm --env-file .env IMAGE export --site /app/out/site
# The HTTP server has no authentication: publish the port only on 127.0.0.1 or behind
# an authenticating reverse proxy (see docs/deployment.md).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install the package only (no tests, no .env).
COPY pyproject.toml README.md LICENSE /tmp/build/
COPY src /tmp/build/src
RUN pip install --no-cache-dir /tmp/build && rm -rf /tmp/build

# Non-root user; /app/out is writable so exports (and a named volume there) work.
RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin app \
    && mkdir -p /app/out \
    && chown app:app /app/out
WORKDIR /app
USER app

EXPOSE 8000

# Passes when something accepts connections on port 8000 (the serve command).
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import socket; socket.create_connection(('127.0.0.1', 8000), 3).close()"]

ENTRYPOINT ["litellm-lens"]
CMD ["serve", "--transport", "http", "--host", "0.0.0.0", "--port", "8000"]
