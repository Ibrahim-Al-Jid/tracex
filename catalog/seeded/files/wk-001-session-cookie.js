const express = require('express');
const session = require('express-session');

const app = express();
app.use(session({ secret: 'seeded', cookie: { secure: false, httpOnly: true } }));

module.exports = app;
