"""G-20: the Terraform task environment must satisfy the app's own production
guard (G-18). Before this test the Terraform set APP_ENV=staging (not a valid
value), COOKIE_SECURE=false and S3 variable names the app never reads, so the
service could not have started."""

from __future__ import annotations

import re
from pathlib import Path

from recruiter_ai.infra.settings import Settings, production_config_problems

TF = Path(__file__).resolve().parents[3] / "infra" / "terraform"
ECS = (TF / "modules" / "ecs" / "main.tf").read_text()
APP_URL = "https://app.example.com"


def _task_environment() -> dict[str, str]:
    block = ECS[ECS.index("app_environment = ["):ECS.index("app_secrets = [")]
    env = dict(re.findall(r'name\s*=\s*"([A-Z_]+)",\s*value\s*=\s*([^}]+?)\s*}', block))
    resolved = {}
    for name, raw in env.items():
        raw = raw.strip()
        if raw.startswith('"'):
            resolved[name] = raw.strip('"')
        elif raw == "var.app_url":
            resolved[name] = APP_URL
        else:  # other variables / functions: representative values
            resolved[name] = {"REDIS_PORT": "6379"}.get(name, "placeholder")
    return resolved


def test_task_environment_passes_the_production_guard() -> None:
    env = _task_environment()
    assert env["APP_ENV"] == "production"
    fields = {k.lower(): v for k, v in env.items() if k.lower() in Settings.model_fields}
    unknown = [k for k in env if k.lower() not in Settings.model_fields]
    assert unknown == [], f"Terraform sets variables the app does not read: {unknown}"
    # Secrets come from Secrets Manager (app_secrets); the operator fills the
    # keys after the first apply. Representative values here.
    secrets = _task_secrets()
    for name in ("GEMINI_API_KEY", "RESEND_API_KEY", "REGISTRATION_CODES", "PROXY_SECRET"):
        assert name in secrets, f"{name} must reach the tasks from Secrets Manager"
    settings = Settings(
        _env_file=None,
        **fields,
        secret_key="x" * 48,
        database_url="postgresql+asyncpg://u:p@db.internal.example:5432/recruiter_ai",
        gemini_api_key="g-key",
        resend_api_key="re-key",
        proxy_secret="p" * 48,
    )
    assert production_config_problems(settings) == []


def _task_secrets() -> list[str]:
    block = ECS[ECS.index("app_secrets = ["):]
    block = block[: block.index("]")]
    return re.findall(r'name\s*=\s*"([A-Z_]+)"', block)


def test_pilot_alarms_exist() -> None:
    """Audit 2026-12-13: someone is told when partners hit errors, the worker
    stops, emails fail or the AI ceiling is reached."""
    mon = (TF / "modules" / "monitoring" / "main.tf").read_text()
    root = (TF / "main.tf").read_text()
    assert 'module "monitoring"' in root
    for alarm in ('"api_5xx"', '"alb_5xx"', '"unhealthy_targets"', '"worker_down"', "email_failures",
                  "ai_limit_worker", '"db_storage"'):
        assert alarm in mon, alarm
    assert '"containerInsights"' in ECS  # needed by the worker-down alarm


def test_every_task_gets_the_shared_settings_and_secrets() -> None:
    for family in ("api", "worker", "migrate"):
        block = ECS[ECS.index(f'resource "aws_ecs_task_definition" "{family}"'):]
        block = block[: block.index("logConfiguration")]
        assert "environment = local.app_environment" in block, family
        assert "secrets     = local.app_secrets" in block, family


def test_http_only_redirects_and_api_rule_matches_api_paths() -> None:
    alb = (TF / "modules" / "alb" / "main.tf").read_text()
    http = alb[alb.index('resource "aws_lb_listener" "http"'):alb.index('resource "aws_lb_listener" "https"')]
    assert 'type = "redirect"' in http and '"HTTPS"' in http
    assert '"/v1/*"' in alb and '"/api/*"' not in alb


def test_database_is_encrypted_and_protected() -> None:
    rds = (TF / "modules" / "rds" / "main.tf").read_text()
    for setting in ("storage_encrypted      = true", "deletion_protection    = true", "skip_final_snapshot    = false", '"rds.force_ssl"'):
        assert setting in rds, setting


def test_empty_secret_placeholders_count_as_unset() -> None:
    settings = Settings(_env_file=None, gemini_api_key="", resend_api_key="  ")
    assert settings.gemini_api_key is None and settings.resend_api_key is None


def test_d5_data_stays_in_india() -> None:
    """D5: candidates are told their data is stored in India; the only region
    Terraform accepts is Mumbai, and every module takes the root region."""
    variables = (TF / "variables.tf").read_text()
    block = variables[variables.index('variable "aws_region"'):]
    block = block[: block.index("\n}\n") + 3]
    assert 'default     = "ap-south-1"' in block
    assert 'contains(["ap-south-1"], var.aws_region)' in block
    for path in TF.rglob("*.tf"):
        for region in re.findall(r'region\s*=\s*"([a-z]{2}-[a-z]+-\d)"', path.read_text()):
            assert region == "ap-south-1", f"{path}: hard-coded region {region}"
