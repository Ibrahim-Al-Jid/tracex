import { NestFactory } from "@nestjs/core";
async function bootstrap() {
  const app = await NestFactory.create(AppModule);
  app.enableCors({ origin: "https://app.example.test", credentials: true });
}
