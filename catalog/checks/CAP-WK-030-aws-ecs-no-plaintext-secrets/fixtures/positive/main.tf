resource "aws_ecs_task_definition" "app" {
  family                   = "app"
  requires_compatibilities = ["FARGATE"]
  container_definitions = jsonencode([
    {
      name        = "app"
      image       = "node:20.11.1"
      environment = [{ name = "AWS_SECRET_ACCESS_KEY", value = "example" }]
    }
  ])
}
