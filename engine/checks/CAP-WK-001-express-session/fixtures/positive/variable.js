const express = require('express');
const session = require('express-session');
const app = express();
const sessionConfig = {
  secret: 'k',
  cookie: { secure: false, httpOnly: true },
};
app.use(session(sessionConfig));
module.exports = app;
