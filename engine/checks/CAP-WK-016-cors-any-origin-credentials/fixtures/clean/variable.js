const express = require('express');
const cors = require('cors');
const app = express();
// Variables whose options are an allow-list, or a wildcard without credentials, are outside this rule.
const listOptions = { origin: ['https://app.example.test'], credentials: true };
const openOptions = { origin: true };
app.use(cors(listOptions));
app.use('/public', cors(openOptions));
module.exports = app;
