const express = require('express');
const session = require('express-session');
const app = express();
app.use(session({ secret: 'k', cookie: { secure: true, httpOnly: true } }));
// A session with no cookie options at all is not flagged: framework defaults are out of scope for this rule.
app.use(session({ secret: 'k2' }));
module.exports = app;
