variable "environment" { type = string }
variable "resume_bucket_arn" { type = string }
variable "secrets_arn" { type = string }

data "aws_iam_policy_document" "ecs_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "task_execution_role" {
  name               = "recruiter-ai-${var.environment}-ecs-execution-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume_role.json
}

resource "aws_iam_role_policy_attachment" "execution_standard" {
  role       = aws_iam_role.task_execution_role.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_policy" "execution_secrets" {
  name        = "recruiter-ai-${var.environment}-execution-secrets"
  description = "Allow ECS task execution to read secrets from Secrets Manager"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["secretsmanager:GetSecretValue"]
      Resource = [var.secrets_arn]
    }]
  })
}

resource "aws_iam_role_policy_attachment" "execution_secrets" {
  role       = aws_iam_role.task_execution_role.name
  policy_arn = aws_iam_policy.execution_secrets.arn
}

resource "aws_iam_role" "task_role" {
  name               = "recruiter-ai-${var.environment}-ecs-task-role"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume_role.json
}

resource "aws_iam_policy" "task_s3_policy" {
  name        = "recruiter-ai-${var.environment}-task-s3-policy"
  description = "Least privilege S3 access for Recruiter AI resume operations"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"] # delete: erasure (D5)
        Resource = ["${var.resume_bucket_arn}/*"]
      },
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"] # the erasure log (F13)
        Resource = [var.resume_bucket_arn]
      },
    ]
  })
}

resource "aws_iam_role_policy_attachment" "task_s3" {
  role       = aws_iam_role.task_role.name
  policy_arn = aws_iam_policy.task_s3_policy.arn
}

output "task_execution_role_arn" { value = aws_iam_role.task_execution_role.arn }
output "task_role_arn" { value = aws_iam_role.task_role.arn }
