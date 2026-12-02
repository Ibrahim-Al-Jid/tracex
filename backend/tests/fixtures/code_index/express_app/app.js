const express = require('express');
const helmet = require('helmet');
const usersRouter = require('./routes/users');
const { requireAuth } = require('./controllers/auth');
const config = require(process.env.CONFIG_PATH);
const missing = require('./not-there');

const app = express();
// app.get('/commented-out', handler);
const note = "app.get('/in-a-string', handler)";

app.use(helmet());
app.use(express.json());
app.use('/users', requireAuth, usersRouter);
app.get('/health', (req, res) => {
  res.json({ ok: true, note });
});
app.post(`/items/${config.version}`, function create(req, res) {
  res.sendStatus(201);
});
app.get(config.dynamicPath, unknownHandler);

function start(port) {
  return app.listen(port);
}

module.exports = { app, start };
