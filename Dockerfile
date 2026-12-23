FROM node:24-slim AS web
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY prag/ prag/
COPY data/ data/
COPY --from=web /src/prag/static/dist prag/static/dist
RUN useradd --create-home app && mkdir /storage && chown app /storage
USER app
ENV PRAG_STORAGE_DIR=/storage PYTHONUNBUFFERED=1
VOLUME /storage
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/live')"]
CMD ["uvicorn", "prag.api:app", "--host", "0.0.0.0", "--port", "8000"]
