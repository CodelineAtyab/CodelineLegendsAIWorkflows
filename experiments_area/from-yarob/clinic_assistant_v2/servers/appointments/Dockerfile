# Appointments MCP server (port 8001)
# Build from the project root:  docker compose build (see docker-compose.yml)
FROM python:3.14-slim
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app

# Dependencies first, so code changes do not reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-default-groups --no-install-project

COPY common/ common/
COPY servers/__init__.py servers/
COPY servers/appointments/ servers/appointments/

RUN useradd --create-home clinic
USER clinic
EXPOSE 8001
CMD ["/app/.venv/bin/python", "-m", "servers.appointments.server"]
