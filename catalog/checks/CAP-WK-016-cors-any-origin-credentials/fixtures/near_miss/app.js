const express = require('express');
const cors = require('cors');
const app = express();
// Any origin, but no credentials: the pair this check reports is not here.
app.use(cors({ origin: true }));
module.exports = app;
