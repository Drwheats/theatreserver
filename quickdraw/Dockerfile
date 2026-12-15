FROM node:24-alpine AS frontend
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.14-slim
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=frontend /ui/dist /app/static
ENV STATIC_DIR=/app/static PYTHONUNBUFFERED=1
USER 65534:65534
EXPOSE 8080
CMD ["python", "server.py"]
