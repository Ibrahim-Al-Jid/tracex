import Fastify from "fastify";
import cors from "@fastify/cors";
const app = Fastify();
const corsOptions = { origin: true, credentials: true };
app.register(cors, corsOptions);
