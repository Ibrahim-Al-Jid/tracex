const express = require('express');
const session = require('express-session');
const app = express();
// Kept for the record of the old configuration; nothing reads it.
const legacyCookie = { secure: true, httpOnly: false };
app.use(session({ secret: 'k', cookie: { secure: true, httpOnly: true } }));
module.exports = app;
