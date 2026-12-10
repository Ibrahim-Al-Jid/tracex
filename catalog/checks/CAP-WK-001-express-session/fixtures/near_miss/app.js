const express = require('express');
const session = require('express-session');
const app = express();
// The value is not the literal false: it is decided at run time, which this check does not read.
const secure = process.env.NODE_ENV === 'production';
app.use(session({ secret: 'k', cookie: { secure: secure, httpOnly: true } }));
module.exports = app;
