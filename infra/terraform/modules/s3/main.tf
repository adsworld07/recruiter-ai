variable "environment" { type = string }
variable "aws_region" { type = string }

resource "aws_s3_bucket" "resumes" {
  bucket        = "recruiter-ai-resumes-${var.environment}-${var.aws_region}"
  force_destroy = false
  tags          = { Name = "recruiter-ai-${var.environment}-resumes" }
}

resource "aws_s3_bucket_public_access_block" "resumes_pab" {
  bucket                  = aws_s3_bucket.resumes.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "resumes_sse" {
  bucket = aws_s3_bucket.resumes.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "resumes_lifecycle" {
  bucket = aws_s3_bucket.resumes.id
  rule {
    id     = "abort-multipart-uploads"
    status = "Enabled"
    filter {} # the whole bucket; required by the AWS provider
    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

output "bucket_name" { value = aws_s3_bucket.resumes.id }
output "bucket_arn" { value = aws_s3_bucket.resumes.arn }
