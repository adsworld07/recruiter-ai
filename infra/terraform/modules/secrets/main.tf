variable "environment" { type = string }
variable "database_url" { type = string }
variable "secret_key" { type = string }

resource "aws_secretsmanager_secret" "app_secrets" {
  name                    = "recruiter-ai/${var.environment}/app-secrets"
  recovery_window_in_days = 7
  tags                    = { Name = "recruiter-ai-${var.environment}-app-secrets" }
}

resource "aws_secretsmanager_secret_version" "app_secrets_version" {
  secret_id     = aws_secretsmanager_secret.app_secrets.id
  secret_string = jsonencode({
    DATABASE_URL         = var.database_url
    SECRET_KEY           = var.secret_key
    # Filled in by an operator in Secrets Manager after the first apply;
    # ignore_changes below keeps Terraform from overwriting them.
    GEMINI_API_KEY       = ""
    RESEND_API_KEY       = ""
    # The same value as the website (Vercel env PROXY_SECRET); the API refuses to start without it.
    PROXY_SECRET         = ""
    LLM_DEFAULT_PROVIDER = "gemini"
    # B-16 forwarded resumes. Empty = roles have no forwarding address. Both are needed.
    INBOUND_DOMAIN        = ""
    RESEND_WEBHOOK_SECRET = ""
    # D28 calendar sync. Empty = that provider is not offered. CALENDAR_TOKEN_KEY
    # (32 random bytes, base64) is required once either provider is set.
    GOOGLE_OAUTH_CLIENT_ID        = ""
    GOOGLE_OAUTH_CLIENT_SECRET    = ""
    MICROSOFT_OAUTH_CLIENT_ID     = ""
    MICROSOFT_OAUTH_CLIENT_SECRET = ""
    CALENDAR_TOKEN_KEY            = ""
    # Pilot sign-up codes, comma-separated. Empty with no allowed domains =
    # no new workspaces (invitations still work).
    REGISTRATION_CODES            = ""
  })

  lifecycle {
    ignore_changes = [secret_string]
  }
}

output "secrets_arn" { value = aws_secretsmanager_secret.app_secrets.arn }
