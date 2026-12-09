import express from 'express';
import cors from 'cors';
const app = express();
app.use(cors({ credentials: true, maxAge: 600, origin: ['https://app.example.test'] }));
export default app;
