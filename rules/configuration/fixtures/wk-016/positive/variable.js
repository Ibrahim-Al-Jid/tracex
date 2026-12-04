const express = require('express');
const cors = require('cors');
const app = express();
const corsOptions = {
  origin: true,
  credentials: true,
};
app.use(cors(corsOptions));
module.exports = app;
