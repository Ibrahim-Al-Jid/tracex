# Fixture: the positive image with the root user corrected. The account is created and the image runs as its uid.
FROM python:3.12-slim
WORKDIR /app
COPY app.py /app/app.py
RUN useradd --system --uid 10001 app
USER 10001
CMD ["python", "/app/app.py"]
