variable "aws_region" {
  description = "AWS region for deployment. D5: candidate data is stored in India (Mumbai)."
  type        = string
  default     = "ap-south-1"

  validation {
    # Candidates are told their data is stored in India (G-15 notice). A
    # different region needs a new decision and a new notice.
    condition     = contains(["ap-south-1"], var.aws_region)
    error_message = "D5: candidate data must be stored in India; aws_region must be ap-south-1 (Mumbai)."
  }
}

variable "environment" {
  description = "Deployment environment name"
  type        = string
  default     = "staging"
}

variable "vpc_cidr" {
  description = "CIDR block for VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "db_name" {
  description = "PostgreSQL database name"
  type        = string
  default     = "recruiter_ai_staging"
}

variable "db_username" {
  description = "PostgreSQL master username"
  type        = string
  default     = "recruiter_ai_master"
}

variable "certificate_arn" {
  description = "ACM certificate ARN for domain_name (required: the app refuses to run without HTTPS)"
  type        = string

  validation {
    condition     = startswith(var.certificate_arn, "arn:aws:acm:")
    error_message = "certificate_arn must be an ACM certificate ARN; Recruiter AI only serves HTTPS."
  }
}

variable "domain_name" {
  description = "Public host name of the app, e.g. app.example.com (DNS points at the ALB)"
  type        = string

  validation {
    condition     = length(var.domain_name) > 3 && !startswith(var.domain_name, "http")
    error_message = "domain_name is a host name such as app.example.com, without a scheme."
  }
}

variable "cors_extension_ids" {
  description = "Comma-separated Chrome extension ids allowed to call the API"
  type        = string
  default     = ""
}

variable "from_email" {
  description = "Sender address for screening emails (sender identity is decided under D5)"
  type        = string
  default     = "no-reply@recruiter-ai.example"
}

variable "image_tag" {
  description = "Image tag to deploy for api, worker, migrate and web"
  type        = string
  default     = "staging-latest"
}

variable "registration_allowed_domains" {
  description = "Comma-separated email domains whose people may create a workspace (pilot partners). Sign-up codes go in Secrets Manager (REGISTRATION_CODES)."
  type        = string
  default     = ""
}

variable "support_email" {
  description = "Where in-app \"Report a problem\" messages are emailed (they are always stored too)"
  type        = string
  default     = ""
}

variable "alarm_email" {
  description = "On-call address subscribed to every alarm (confirm the email AWS sends once)"
  type        = string
  default     = ""
}
