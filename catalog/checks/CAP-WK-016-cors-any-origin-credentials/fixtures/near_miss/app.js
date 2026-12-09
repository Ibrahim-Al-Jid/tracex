const express = require('express');
const cors = require('cors');
const app = express();

// Both settings in an object that never reaches cors(), beside a cors() call that takes any origin without credentials.
function other(options) {
  return (req, res, next) => next();
}

app.use(other({ origin: true, credentials: true }));
app.use(cors({ origin: true, credentials: false }));
module.exports = app;
