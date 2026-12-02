const express = require('express');
const cors = require('cors');
const app = express();
// A fixed allow-list with credentials, and a wildcard without credentials, are both outside this rule.
app.use(cors({ origin: ['https://app.example.test'], credentials: true }));
app.use('/public', cors({ origin: true }));
module.exports = app;
