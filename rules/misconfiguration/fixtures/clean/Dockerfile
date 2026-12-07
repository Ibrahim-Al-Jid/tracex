# Fixture: the same image with a user of its own, which is what the remediation asks for.
FROM python:3.12-slim
WORKDIR /app
COPY app.py /app/app.py
RUN useradd --system --uid 10001 app
USER app
CMD ["python", "/app/app.py"]
