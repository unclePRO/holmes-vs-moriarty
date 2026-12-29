# Stage 1: Build the React/TypeScript frontend
FROM node:22-slim AS web-build
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# Stage 2: Python + git runtime serving both API and built web app
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOLMES_HOST=0.0.0.0 \
    HOLMES_ALLOWED_HOSTS=* \
    PORT=8000

RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
COPY bundle_gen/requirements.txt bundle_gen/
COPY faults/requirements.txt faults/
COPY agent/core/requirements.txt agent/core/
COPY agent/tools/requirements.txt agent/tools/
COPY platform_api/requirements.txt platform_api/
RUN pip install -r requirements.txt

COPY . .
COPY --from=web-build /app/web/dist /app/web/dist

# Pre-build synthetic practice bundles so first HTTP request is fast
RUN python -m benchmark.build_practice_bundles

EXPOSE 8000
CMD ["python", "-m", "platform_api"]
