resource "aws_ecs_task_definition" "app" {
  family                   = "app"
  requires_compatibilities = ["FARGATE"]
  container_definitions = jsonencode([
    {
      name        = "app"
      image       = "node:20.11.1"
      environment = [{ name = "LOG_LEVEL", value = "info" }]
    }
  ])
}
