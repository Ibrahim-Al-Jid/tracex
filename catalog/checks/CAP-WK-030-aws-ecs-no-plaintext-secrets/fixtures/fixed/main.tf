resource "aws_ecs_task_definition" "app" {
  family                   = "app"
  requires_compatibilities = ["FARGATE"]
  container_definitions = jsonencode([
    {
      name    = "app"
      image   = "node:20.11.1"
      secrets = [{ name = "AWS_SECRET_ACCESS_KEY", valueFrom = "arn:aws:secretsmanager:eu-west-1:000000000000:secret:app" }]
    }
  ])
}
