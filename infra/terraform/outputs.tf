output "alb_dns_name" {
  description = "Public DNS name of the Application Load Balancer"
  value       = module.alb.alb_dns_name
}

output "ecr_api_repository_url" {
  description = "ECR repository URL for the API image"
  value       = module.ecr.api_repository_url
}

output "ecr_web_repository_url" {
  description = "ECR repository URL for the Web image"
  value       = module.ecr.web_repository_url
}

output "rds_endpoint" {
  description = "PostgreSQL RDS instance endpoint"
  value       = module.rds.endpoint
}

output "redis_endpoint" {
  description = "ElastiCache Redis primary endpoint"
  value       = module.elasticache.endpoint
}

output "s3_resume_bucket_name" {
  description = "Private S3 bucket name for resumes"
  value       = module.s3.bucket_name
}

output "app_url" {
  description = "Public URL of the app (point DNS for domain_name at alb_dns_name)"
  value       = "https://${var.domain_name}"
}

output "ecs_cluster_name" {
  description = "ECS cluster"
  value       = module.ecs.cluster_name
}

output "migrate_task_family" {
  description = "Run this task (see modules/ecs) before rolling out a new image"
  value       = module.ecs.migrate_task_family
}

output "app_subnet_ids" {
  description = "Private subnets for the migrate task"
  value       = module.networking.app_subnet_ids
}

output "ecs_tasks_security_group_id" {
  description = "Security group for the migrate task"
  value       = module.ecs.ecs_tasks_security_group_id
}

output "alarm_topic_arn" {
  description = "SNS topic every alarm publishes to"
  value       = module.monitoring.alarm_topic_arn
}
