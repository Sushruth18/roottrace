# obs-smoke stand-in. Built and loaded into kind by deploy/observability/smoke/run.sh.
FROM python:3.12.16-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY app.py drive.py ./
USER 10001
EXPOSE 8000
CMD ["opentelemetry-instrument", "python", "app.py"]
