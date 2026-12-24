FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 TZ=Asia/Bangkok OIL_HTTP_BIND=0.0.0.0
RUN pip install --no-cache-dir "psycopg[binary]>=3.2,<4"
WORKDIR /app
COPY index.html ./
COPY server/oil_server.py server/config.json ./server/
EXPOSE 8095
HEALTHCHECK --interval=30s --timeout=8s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8095/api/health',timeout=7)" || exit 1
CMD ["python", "server/oil_server.py"]
