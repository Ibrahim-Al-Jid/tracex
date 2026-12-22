import Koa from "koa";
import cors from "@koa/cors";
const app = new Koa();
app.use(cors({ origin: "https://app.example.test", credentials: true }));
