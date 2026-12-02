const express = require('express');
const session = require('express-session');
const app = express();
app.use(session({ secret: 'k', cookie: { secure: true, httpOnly: false } }));
module.exports = app;
