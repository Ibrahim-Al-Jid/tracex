import Koa from "koa";
import cors from "@koa/cors";
const app = new Koa();
const base = { credentials: true };
app.use(cors({ ...base }));
