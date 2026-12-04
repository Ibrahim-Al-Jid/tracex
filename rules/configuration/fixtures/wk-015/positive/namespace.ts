import express from 'express';
import * as errorHandler from 'errorhandler';
const app = express();
app.use(errorHandler());
export default app;
