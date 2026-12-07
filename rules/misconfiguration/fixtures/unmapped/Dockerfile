# Fixture: an image with three failing HIGH or CRITICAL checks. DS-0002 is the one a capability ships, so it becomes a
# finding; DS-0029 and DS-0031 are checks no capability owns, and the run must say so rather than drop them quietly.
FROM ubuntu:latest
RUN apt-get update && apt-get install -y curl
ENV API_TOKEN=abc123
USER root
CMD ["bash"]
