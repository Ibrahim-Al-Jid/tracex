const express = require('express');
const cors = require('cors');
const app = express();

// An options object with both settings, passed to a middleware that is not cors.
function other(options) {
  return (req, res, next) => next();
}

const sharedOptions = { origin: true, credentials: true };
app.use(other(sharedOptions));
app.use(cors({ origin: ['https://app.example.test'], credentials: true }));
module.exports = app;
