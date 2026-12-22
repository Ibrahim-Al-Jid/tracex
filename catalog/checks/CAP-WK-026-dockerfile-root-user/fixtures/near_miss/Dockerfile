# Fixture: a root user in a build stage and a non-root user in the image that ships. A reader grepping for USER root
# finds one; the final image is not root, so the check must stay quiet.
FROM python:3.12-slim AS build
WORKDIR /app
COPY app.py /app/app.py
USER root
RUN python -m compileall /app

FROM python:3.12-slim
WORKDIR /app
COPY --from=build /app /app
RUN useradd --system --uid 10001 app
USER app
CMD ["python", "/app/app.py"]
