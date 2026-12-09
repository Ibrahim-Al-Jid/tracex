const express = require('express');
const session = require('express-session');
const app = express();

// The same setting in a cookie this rule does not own: a local middleware's options object, and a response cookie set
// directly. Neither is an express-session options object, so a check that fires here is matching the words.
function cookieGate(options) {
  return (req, res, next) => next();
}

app.use(cookieGate({ cookie: { secure: false } }));
app.use(session({ secret: 'k', cookie: { secure: true, httpOnly: true } }));
app.get('/token', (req, res) => {
  res.cookie('csrf', 'x', { secure: false, httpOnly: true });
  res.end();
});
module.exports = app;
