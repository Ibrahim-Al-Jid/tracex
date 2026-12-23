import { NestFactory } from "@nestjs/core";
const corsOptions = { origin: true, credentials: true };
async function bootstrap() {
  const app = await NestFactory.create(AppModule);
  app.enableCors(corsOptions);
}
