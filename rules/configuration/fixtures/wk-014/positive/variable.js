const express = require('express');
const session = require('express-session');
const app = express();
const sessionConfig = {
  secret: 'k',
  cookie: { secure: true, httpOnly: false },
};
app.use(session(sessionConfig));
module.exports = app;
