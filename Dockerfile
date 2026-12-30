# One recipe for every service: docker build --build-arg SERVICE=catalog .
FROM python:3.13-slim AS build
ARG SERVICE
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
RUN pip install --no-cache-dir uv==0.9.18
COPY pyproject.toml uv.lock ./
COPY libs libs
COPY services services
RUN uv sync --locked --no-dev --no-editable --package "$SERVICE"

FROM python:3.13-slim
ARG SERVICE
ENV SERVICE=$SERVICE PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
RUN useradd --system --no-create-home --uid 10001 app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
USER app
EXPOSE 8000
# exec makes uvicorn process 1, so it receives the stop signal and can finish its work.
CMD ["sh", "-c", "exec uvicorn \"$SERVICE.main:app\" --host 0.0.0.0 --port 8000 --no-access-log --timeout-graceful-shutdown 20"]
