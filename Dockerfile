FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CBPM_DB=/app/data/cbpm.db
WORKDIR /app
RUN useradd -r -u 10001 -m cbpm
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY cbpm ./cbpm
COPY scripts ./scripts
COPY config ./config
COPY reports ./reports
# Kopie außerhalb des Volumes: ein neuer Bericht im Image wird so auch nach Redeploy angezeigt
COPY reports ./reports_seed
RUN mkdir -p /app/data && chown -R cbpm:cbpm /app/data /app/reports /app/config
USER cbpm
EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/health')" || exit 1
CMD ["python", "-m", "cbpm", "api"]
