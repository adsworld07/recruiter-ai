variable "environment" { type = string }
variable "vpc_id" { type = string }
variable "db_subnet_ids" { type = list(string) }
variable "ecs_security_group_id" { type = string }
variable "db_name" { type = string }
variable "db_username" { type = string }
variable "db_password" { type = string }

resource "aws_db_subnet_group" "db" {
  name       = "recruiter-ai-${var.environment}-db-subnet-group"
  subnet_ids = var.db_subnet_ids
  tags       = { Name = "recruiter-ai-${var.environment}-db-subnet-group" }
}

resource "aws_security_group" "rds" {
  name        = "recruiter-ai-${var.environment}-rds-sg"
  description = "Allow inbound PostgreSQL traffic from ECS app tasks only"
  vpc_id      = var.vpc_id

  ingress {
    description     = "PostgreSQL from ECS tasks"
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [var.ecs_security_group_id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "recruiter-ai-${var.environment}-rds-sg" }
}

resource "aws_db_parameter_group" "pg16" {
  name   = "recruiter-ai-${var.environment}-pg16"
  family = "postgres16"

  # Encrypt every connection to the database.
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }

  parameter {
    name  = "shared_preload_libraries"
    value = "vector"
  }
  tags = { Name = "recruiter-ai-${var.environment}-pg16-params" }
}

resource "aws_db_instance" "postgres" {
  identifier             = "recruiter-ai-${var.environment}-postgres"
  engine                 = "postgres"
  engine_version         = "16.3"
  instance_class         = "db.t4g.micro"
  allocated_storage      = 20
  max_allocated_storage  = 50
  storage_type           = "gp3"
  db_name                = var.db_name
  username               = var.db_username
  password               = var.db_password
  db_subnet_group_name   = aws_db_subnet_group.db.name
  vpc_security_group_ids = [aws_security_group.rds.id]
  parameter_group_name   = aws_db_parameter_group.pg16.name
  multi_az               = false
  publicly_accessible    = false
  storage_encrypted      = true
  skip_final_snapshot    = false
  final_snapshot_identifier = "recruiter-ai-${var.environment}-postgres-final"
  deletion_protection    = true
  backup_retention_period = 7
  copy_tags_to_snapshot  = true

  tags = { Name = "recruiter-ai-${var.environment}-postgres" }
}

output "endpoint" { value = aws_db_instance.postgres.endpoint }
output "identifier" { value = aws_db_instance.postgres.identifier }
