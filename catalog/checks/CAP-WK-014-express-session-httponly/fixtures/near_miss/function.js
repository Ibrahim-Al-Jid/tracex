const express = require('express');
const session = require('express-session');
const app = express();
function sessionConfig() {
  return { secret: 'k', cookie: { secure: true, httpOnly: false } };
}
app.use(session(sessionConfig()));
module.exports = app;
