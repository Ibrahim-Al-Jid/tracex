const express = require('express');
const session = require('express-session');
const app = express();

function adminApp() {
  const admin = express();
  admin.use(session({ secret: 'a', cookie: { secure: false } }));
  return admin;
}

function publicApp() {
  const pub = express();
  pub.use(session({ secret: 'b', cookie: { secure: false } }));
  return pub;
}

app.use('/admin', adminApp());
app.use('/', publicApp());
module.exports = app;
