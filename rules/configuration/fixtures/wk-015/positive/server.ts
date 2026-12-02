import express from 'express';
import errorhandler from 'errorhandler';
const app = express();
app.use(errorhandler({ log: true }));
export default app;
