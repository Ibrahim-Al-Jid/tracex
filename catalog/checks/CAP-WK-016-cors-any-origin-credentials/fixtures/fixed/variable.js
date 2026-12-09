const express = require('express');
const cors = require('cors');
const app = express();
const corsOptions = {
  origin: ['https://app.example.test'],
  credentials: true,
};
app.use(cors(corsOptions));
module.exports = app;
