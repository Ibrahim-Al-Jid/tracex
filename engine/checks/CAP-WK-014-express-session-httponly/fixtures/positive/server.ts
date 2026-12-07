import express from 'express';
import session from 'express-session';
const app = express();
app.use(session({ secret: 'k', cookie: { httpOnly: false, sameSite: 'lax' } }));
export default app;
