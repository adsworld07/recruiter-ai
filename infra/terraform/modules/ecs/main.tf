variable "environment" { type = string }
variable "aws_region" { type = string }
variable "vpc_id" { type = string }
variable "app_subnet_ids" { type = list(string) }
variable "alb_security_group_id" { type = string }
variable "api_target_group_arn" { type = string }
variable "web_target_group_arn" { type = string }
variable "task_execution_role_arn" { type = string }
variable "task_role_arn" { type = string }
variable "ecr_api_image" { type = string }
variable "ecr_web_image" { type = string }
variable "secrets_arn" { type = string }
variable "redis_host" { type = string }
variable "redis_port" { type = number }
variable "s3_bucket_name" { type = string }
variable "alb_dns_name" { type = string }
variable "app_url" { type = string }
variable "cors_extension_ids" { type = string }
variable "from_email" { type = string }
variable "registration_allowed_domains" { type = string }
variable "support_email" { type = string }

locals {
  # Settings the API and worker refuse to start without in production (G-18).
  app_environment = [
    { name = "APP_ENV", value = "production" },
    { name = "APP_URL", value = var.app_url },
    { name = "COOKIE_SECURE", value = "true" },
    { name = "CORS_ALLOWED_ORIGINS", value = var.app_url },
    { name = "CORS_EXTENSION_IDS", value = var.cors_extension_ids },
    { name = "TRUST_FORWARDED_FOR", value = "true" }, # behind the ALB
    { name = "REDIS_HOST", value = var.redis_host },
    { name = "REDIS_PORT", value = tostring(var.redis_port) },
    { name = "STORAGE_BACKEND", value = "s3" },
    { name = "STORAGE_S3_BUCKET", value = var.s3_bucket_name },
    { name = "STORAGE_S3_REGION", value = var.aws_region }, # credentials come from the task role
    { name = "FROM_EMAIL", value = var.from_email },
    # Who may create a new workspace during the pilot (codes are a secret below).
    { name = "REGISTRATION_ALLOWED_DOMAINS", value = var.registration_allowed_domains },
    { name = "SUPPORT_EMAIL", value = var.support_email },
  ]
  app_secrets = [
    { name = "DATABASE_URL", valueFrom = "${var.secrets_arn}:DATABASE_URL::" },
    { name = "SECRET_KEY", valueFrom = "${var.secrets_arn}:SECRET_KEY::" },
    { name = "GEMINI_API_KEY", valueFrom = "${var.secrets_arn}:GEMINI_API_KEY::" },
    { name = "RESEND_API_KEY", valueFrom = "${var.secrets_arn}:RESEND_API_KEY::" },
    { name = "PROXY_SECRET", valueFrom = "${var.secrets_arn}:PROXY_SECRET::" },
    { name = "INBOUND_DOMAIN", valueFrom = "${var.secrets_arn}:INBOUND_DOMAIN::" },
    { name = "RESEND_WEBHOOK_SECRET", valueFrom = "${var.secrets_arn}:RESEND_WEBHOOK_SECRET::" },
    { name = "GOOGLE_OAUTH_CLIENT_ID", valueFrom = "${var.secrets_arn}:GOOGLE_OAUTH_CLIENT_ID::" },
    { name = "GOOGLE_OAUTH_CLIENT_SECRET", valueFrom = "${var.secrets_arn}:GOOGLE_OAUTH_CLIENT_SECRET::" },
    { name = "MICROSOFT_OAUTH_CLIENT_ID", valueFrom = "${var.secrets_arn}:MICROSOFT_OAUTH_CLIENT_ID::" },
    { name = "MICROSOFT_OAUTH_CLIENT_SECRET", valueFrom = "${var.secrets_arn}:MICROSOFT_OAUTH_CLIENT_SECRET::" },
    { name = "CALENDAR_TOKEN_KEY", valueFrom = "${var.secrets_arn}:CALENDAR_TOKEN_KEY::" },
    { name = "REGISTRATION_CODES", valueFrom = "${var.secrets_arn}:REGISTRATION_CODES::" },
  ]
}

resource "aws_ecs_cluster" "main" {
  name = "recruiter-ai-${var.environment}-cluster"
  tags = { Name = "recruiter-ai-${var.environment}-cluster" }

  # RunningTaskCount for the worker-down alarm (modules/monitoring).
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/ecs/recruiter-ai-${var.environment}-api"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/ecs/recruiter-ai-${var.environment}-worker"
  retention_in_days = 14
}

resource "aws_cloudwatch_log_group" "web" {
  name              = "/ecs/recruiter-ai-${var.environment}-web"
  retention_in_days = 14
}

resource "aws_security_group" "ecs_tasks" {
  name        = "recruiter-ai-${var.environment}-ecs-tasks-sg"
  description = "Security group for ECS tasks"
  vpc_id      = var.vpc_id

  ingress {
    description     = "Inbound from ALB to API"
    from_port       = 8000
    to_port         = 8000
    protocol        = "tcp"
    security_groups = [var.alb_security_group_id]
  }

  ingress {
    description     = "Inbound from ALB to Web"
    from_port       = 3000
    to_port         = 3000
    protocol        = "tcp"
    security_groups = [var.alb_security_group_id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "recruiter-ai-${var.environment}-ecs-tasks-sg" }
}

# API Task Definition
resource "aws_ecs_task_definition" "api" {
  family                   = "recruiter-ai-${var.environment}-api"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = var.task_execution_role_arn
  task_role_arn            = var.task_role_arn

  container_definitions = jsonencode([{
    name      = "api"
    image     = var.ecr_api_image
    essential = true
    portMappings = [{
      containerPort = 8000
      hostPort      = 8000
    }]
    environment = local.app_environment
    secrets     = local.app_secrets
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.api.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "api"
      }
    }
  }])
}

# Worker Task Definition
resource "aws_ecs_task_definition" "worker" {
  family                   = "recruiter-ai-${var.environment}-worker"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = var.task_execution_role_arn
  task_role_arn            = var.task_role_arn

  container_definitions = jsonencode([{
    name      = "worker"
    image     = var.ecr_api_image
    command   = ["python", "-m", "arq", "recruiter_ai.worker.WorkerSettings"]
    essential = true
    stopTimeout = 60
    environment = local.app_environment
    secrets     = local.app_secrets
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.worker.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "worker"
      }
    }
  }])
}

# Web Task Definition
resource "aws_ecs_task_definition" "web" {
  family                   = "recruiter-ai-${var.environment}-web"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = var.task_execution_role_arn
  task_role_arn            = var.task_role_arn

  container_definitions = jsonencode([{
    name      = "web"
    image     = var.ecr_web_image
    essential = true
    portMappings = [{
      containerPort = 3000
      hostPort      = 3000
    }]
    environment = [
      # The web app proxies /api/* to the API through the ALB's /v1/* rule.
      { name = "API_INTERNAL_URL", value = var.app_url },
      { name = "PORT", value = "3000" }
    ]
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.web.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "web"
      }
    }
  }])
}

# One-off migration task (G-20A). Run before rolling out a new image:
#   aws ecs run-task --cluster <cluster> --launch-type FARGATE \
#     --task-definition <migrate family> --network-configuration \
#     "awsvpcConfiguration={subnets=[<app subnets>],securityGroups=[<ecs sg>],assignPublicIp=DISABLED}"
# Migrations create the citext and vector extensions themselves.
resource "aws_cloudwatch_log_group" "migrate" {
  name              = "/ecs/recruiter-ai-${var.environment}-migrate"
  retention_in_days = 30
}

resource "aws_ecs_task_definition" "migrate" {
  family                   = "recruiter-ai-${var.environment}-migrate"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "256"
  memory                   = "512"
  execution_role_arn       = var.task_execution_role_arn
  task_role_arn            = var.task_role_arn

  container_definitions = jsonencode([{
    name        = "migrate"
    image       = var.ecr_api_image
    command     = ["python", "-m", "alembic", "upgrade", "head"]
    essential   = true
    environment = local.app_environment
    secrets     = local.app_secrets
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.migrate.name
        "awslogs-region"        = var.aws_region
        "awslogs-stream-prefix" = "migrate"
      }
    }
  }])
}

# Services
resource "aws_ecs_service" "api" {
  name            = "recruiter-ai-${var.environment}-api"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.api.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets         = var.app_subnet_ids
    security_groups = [aws_security_group.ecs_tasks.id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = var.api_target_group_arn
    container_name   = "api"
    container_port   = 8000
  }
}

resource "aws_ecs_service" "worker" {
  name            = "recruiter-ai-${var.environment}-worker"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.worker.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets         = var.app_subnet_ids
    security_groups = [aws_security_group.ecs_tasks.id]
    assign_public_ip = false
  }
}

resource "aws_ecs_service" "web" {
  name            = "recruiter-ai-${var.environment}-web"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.web.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets         = var.app_subnet_ids
    security_groups = [aws_security_group.ecs_tasks.id]
    assign_public_ip = false
  }

  load_balancer {
    target_group_arn = var.web_target_group_arn
    container_name   = "web"
    container_port   = 3000
  }
}

output "ecs_tasks_security_group_id" { value = aws_security_group.ecs_tasks.id }
output "cluster_name" { value = aws_ecs_cluster.main.name }
output "migrate_task_family" { value = aws_ecs_task_definition.migrate.family }
output "worker_service_name" { value = aws_ecs_service.worker.name }
output "api_log_group_name" { value = aws_cloudwatch_log_group.api.name }
output "worker_log_group_name" { value = aws_cloudwatch_log_group.worker.name }
