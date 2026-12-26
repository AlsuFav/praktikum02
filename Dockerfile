FROM python:3.12-slim-bookworm
WORKDIR /opt/folio
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY src/ src/
USER 10002:10002
CMD ["sh", "-c", "exec gunicorn -b 0.0.0.0:${PORT:-8080} -w 1 --threads 5 --timeout 290 src.web:application"]
