variable "environment" { type = string }
variable "vpc_id" { type = string }
variable "cache_subnet_ids" { type = list(string) }
variable "ecs_security_group_id" { type = string }

resource "aws_elasticache_subnet_group" "cache" {
  name       = "recruiter-ai-${var.environment}-cache-subnets"
  subnet_ids = var.cache_subnet_ids
}

resource "aws_security_group" "redis" {
  name        = "recruiter-ai-${var.environment}-redis-sg"
  description = "Allow inbound Redis traffic from ECS tasks only"
  vpc_id      = var.vpc_id

  ingress {
    description     = "Redis port from ECS tasks"
    from_port       = 6379
    to_port         = 6379
    protocol        = "tcp"
    security_groups = [var.ecs_security_group_id]
  }

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "recruiter-ai-${var.environment}-redis-sg" }
}

resource "aws_elasticache_cluster" "redis" {
  cluster_id           = "recruiter-ai-${var.environment}-redis"
  engine               = "redis"
  node_type            = "cache.t4g.micro"
  num_cache_nodes      = 1
  parameter_group_name = "default.redis7"
  engine_version       = "7.1"
  port                 = 6379
  subnet_group_name    = aws_elasticache_subnet_group.cache.name
  security_group_ids   = [aws_security_group.redis.id]

  tags = { Name = "recruiter-ai-${var.environment}-redis" }
}

output "cache_node_address" { value = aws_elasticache_cluster.redis.cache_nodes[0].address }
output "port" { value = aws_elasticache_cluster.redis.port }
output "endpoint" { value = "${aws_elasticache_cluster.redis.cache_nodes[0].address}:${aws_elasticache_cluster.redis.port}" }
