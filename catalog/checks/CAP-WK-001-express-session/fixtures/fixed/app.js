const express = require('express');
const session = require('express-session');
const app = express();
app.use(session({ secret: 'k', cookie: { secure: true, httpOnly: true, sameSite: 'lax' } }));
module.exports = app;
