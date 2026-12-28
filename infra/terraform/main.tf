terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.50"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
  }

  # Backend configuration: uncomment and configure for remote state in S3
  # backend "s3" {
  #   bucket         = "recruiter-ai-terraform-state-ap-south-1"
  #   key            = "staging/terraform.tfstate"
  #   region         = "ap-south-1"
  #   dynamodb_table = "recruiter-ai-terraform-locks"
  #   encrypt        = true
  # }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "recruiter-ai"
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}

resource "random_password" "db_password" {
  length           = 24
  special          = false
}

resource "random_password" "secret_key" {
  length           = 48
  special          = false
}

module "networking" {
  source      = "./modules/networking"
  environment = var.environment
  aws_region  = var.aws_region
  vpc_cidr    = var.vpc_cidr
}

module "ecr" {
  source      = "./modules/ecr"
  environment = var.environment
}

module "s3" {
  source      = "./modules/s3"
  environment = var.environment
  aws_region  = var.aws_region
}

module "iam" {
  source             = "./modules/iam"
  environment        = var.environment
  resume_bucket_arn  = module.s3.bucket_arn
  secrets_arn        = module.secrets.secrets_arn
}

module "secrets" {
  source      = "./modules/secrets"
  environment = var.environment
  database_url = "postgresql+asyncpg://${var.db_username}:${random_password.db_password.result}@${module.rds.endpoint}/${var.db_name}"
  secret_key  = random_password.secret_key.result
}

module "rds" {
  source              = "./modules/rds"
  environment         = var.environment
  vpc_id              = module.networking.vpc_id
  db_subnet_ids       = module.networking.data_subnet_ids
  ecs_security_group_id = module.ecs.ecs_tasks_security_group_id
  db_name             = var.db_name
  db_username         = var.db_username
  db_password         = random_password.db_password.result
}

module "elasticache" {
  source              = "./modules/elasticache"
  environment         = var.environment
  vpc_id              = module.networking.vpc_id
  cache_subnet_ids    = module.networking.data_subnet_ids
  ecs_security_group_id = module.ecs.ecs_tasks_security_group_id
}

module "alb" {
  source            = "./modules/alb"
  environment       = var.environment
  vpc_id            = module.networking.vpc_id
  public_subnet_ids = module.networking.public_subnet_ids
  certificate_arn   = var.certificate_arn
}

module "ecs" {
  source                = "./modules/ecs"
  environment           = var.environment
  aws_region            = var.aws_region
  vpc_id                = module.networking.vpc_id
  app_subnet_ids        = module.networking.app_subnet_ids
  alb_security_group_id = module.alb.alb_security_group_id
  api_target_group_arn  = module.alb.api_target_group_arn
  web_target_group_arn  = module.alb.web_target_group_arn
  task_execution_role_arn = module.iam.task_execution_role_arn
  task_role_arn         = module.iam.task_role_arn
  ecr_api_image         = "${module.ecr.api_repository_url}:${var.image_tag}"
  ecr_web_image         = "${module.ecr.web_repository_url}:${var.image_tag}"
  app_url               = "https://${var.domain_name}"
  cors_extension_ids    = var.cors_extension_ids
  from_email            = var.from_email
  registration_allowed_domains = var.registration_allowed_domains
  support_email         = var.support_email
  secrets_arn           = module.secrets.secrets_arn
  redis_host            = module.elasticache.cache_node_address
  redis_port            = module.elasticache.port
  s3_bucket_name        = module.s3.bucket_name
  alb_dns_name          = module.alb.alb_dns_name
}

module "monitoring" {
  source                      = "./modules/monitoring"
  environment                 = var.environment
  alarm_email                 = var.alarm_email
  alb_arn_suffix              = module.alb.alb_arn_suffix
  api_target_group_arn_suffix = module.alb.api_target_group_arn_suffix
  web_target_group_arn_suffix = module.alb.web_target_group_arn_suffix
  cluster_name                = module.ecs.cluster_name
  worker_service_name         = module.ecs.worker_service_name
  api_log_group_name          = module.ecs.api_log_group_name
  worker_log_group_name       = module.ecs.worker_log_group_name
  db_instance_identifier      = module.rds.identifier
}
