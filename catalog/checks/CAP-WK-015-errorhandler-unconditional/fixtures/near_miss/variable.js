const express = require('express');
const errorhandler = require('errorhandler');
const app = express();
const handler = errorhandler();
app.use(handler);
module.exports = app;
