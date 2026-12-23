FROM node:22-alpine AS frontend-test
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
CMD ["npm", "test"]

FROM frontend-test AS frontend
RUN npm run build

FROM python:3.12-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./

FROM base AS test
RUN pip install --no-cache-dir -r requirements-dev.txt
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

# Last, so it is the default target.
FROM base AS runtime
COPY --from=frontend /frontend/dist ./app/static
RUN useradd --create-home --uid 10001 app
USER app
# gunicorn reads its worker count from WEB_CONCURRENCY.
ENV WEB_CONCURRENCY=2
EXPOSE 8080
# Bootstrap runs before gunicorn, so workers don't race to create the table.
CMD ["sh", "-c", "python -m app.bootstrap && exec gunicorn -b 0.0.0.0:8080 --worker-class gthread --threads 4 'app:create_app()'"]
