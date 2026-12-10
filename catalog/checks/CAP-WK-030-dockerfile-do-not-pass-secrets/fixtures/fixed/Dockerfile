FROM node:20.11.1
RUN --mount=type=secret,id=gh_token,required=true true
CMD ["node", "server.js"]
