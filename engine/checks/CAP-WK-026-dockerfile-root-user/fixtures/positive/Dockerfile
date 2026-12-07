# Fixture: an image that runs as root. Trivy bundled check DS-0002 fails on the USER line.
FROM python:3.12-slim
WORKDIR /app
COPY app.py /app/app.py
USER root
CMD ["python", "/app/app.py"]
