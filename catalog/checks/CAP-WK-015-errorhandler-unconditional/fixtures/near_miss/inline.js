const express = require('express');
const app = express();
app.use(require('errorhandler')());
module.exports = app;
