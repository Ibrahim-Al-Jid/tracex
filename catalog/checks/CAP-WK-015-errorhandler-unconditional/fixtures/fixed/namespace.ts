import express from 'express';
import * as errorHandler from 'errorhandler';
const app = express();
if (process.env.NODE_ENV === 'development') {
  app.use(errorHandler());
}
export default app;
