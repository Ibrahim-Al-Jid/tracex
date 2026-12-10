# The shared clean tree for Dockerfiles: written correctly from the start, so every Dockerfile check must find nothing.
# syntax=docker/dockerfile:1
FROM node:20.11.1-bookworm-slim
ENV NODE_ENV=production
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --omit=dev
COPY . .
USER node
EXPOSE 3000
CMD ["node", "server.js"]
