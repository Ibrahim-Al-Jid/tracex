// Synthetic fixture for the E2.2 run record. Invented code: it names no real project, account or host.
const express = require("express");
const session = require("express-session");

const app = express();
app.use(session({ secret: "synthetic", cookie: { secure: false, httpOnly: true } }));

app.get("/", (req, res) => res.send("ok"));

module.exports = app;
