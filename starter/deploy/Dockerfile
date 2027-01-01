# 一个镜像装下所有题：前端先统一打包，后端共用一个 Python 环境；每个容器用启动参数选一道题。
#   docker build -f deploy/Dockerfile -t saig-app .
#   docker run -p 8100:8100 saig-app 00-starter

FROM node:22-slim AS web
WORKDIR /src
COPY . .
RUN npm ci && npm run build

FROM python:3.12-slim
RUN pip install --no-cache-dir "uv>=0.11,<0.12"
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" HOST=0.0.0.0 SAIG_ROOT=/app
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
COPY packages/kit packages/kit
RUN uv sync --frozen --no-dev
COPY competition.toml ./
COPY --from=web /src/orders orders
RUN useradd --create-home --uid 1000 app && mkdir data && chown app data
USER app
ENTRYPOINT ["python", "-m", "saigkit.run"]
CMD ["00-starter"]
