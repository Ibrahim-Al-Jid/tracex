const express = require('express');
const session = require('express-session');
const app = express();

// An options object with the same shape, handed to a middleware that is not express-session.
function cookieGate(options) {
  return (req, res, next) => next();
}

const gateConfig = { cookie: { secure: false, httpOnly: true } };
app.use(cookieGate(gateConfig));
app.use(session({ secret: 'k', cookie: { secure: true } }));
module.exports = app;
