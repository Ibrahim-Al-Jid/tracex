const express = require('express');
const session = require('express-session');
const app = express();
// The positive tree's second shape, corrected: the options object is built here and passed to session().
const sessionConfig = { secret: 'k', cookie: { secure: true, httpOnly: true } };
app.use(session(sessionConfig));
module.exports = app;
