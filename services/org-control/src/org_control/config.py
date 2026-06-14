from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    app_name: str = "org-control"
    host: str = "127.0.0.1"
    port: int = 8000
    model_mode: str = "stub"
    default_model: str = "agentorg-default"
    reason_model: str = "agentorg-reason"
    code_model: str = "agentorg-code"
    uncensored_model: str = "agentorg-uncensored"
    fast_router_model: str = "agentorg-fast-router"
    litellm_base_url: str = "http://127.0.0.1:4000/v1"
    litellm_api_key: str = "local-dev-placeholder"
    org_control_gateway_token: str = ""
    human_approval_token: str = ""
    audit_dir: Path = Path("runtime/audit")
    audit_retention_days: int = 30
    action_dir: Path = Path("runtime/actions")
    memory_dir: Path = Path("runtime/memory")
    daily_input_dir: Path = Path("runtime/daily-inputs")
    maintenance_dir: Path = Path("runtime/maintenance")
    skill_drafts_dir: Path = Path("runtime/skill-drafts")
    daily_content_max_chars: int = 20_000
    daily_context_max_chars: int = 8_000
    daily_result_max_chars: int = 4_000
    daily_max_urls: int = 3
    memory_char_limit: int = 2200
    user_memory_char_limit: int = 1375
    memory_history_turn_limit: int = 4
    memory_history_char_limit: int = 1800
    memory_history_storage_turn_limit: int = 200
    browser_worker_url: str = "http://browser-worker:8100"
    # Must outlast the browser worker extract deadline (settle + lazy-load scrolling).
    browser_worker_timeout_seconds: int = 45
    browser_worker_response_max_bytes: int = 128_000
    extract_clean_markdown_max_chars: int = 45_000
    search_provider_url: str = "http://searxng:8080"
    search_timeout_seconds: int = 20
    search_response_max_bytes: int = 192_000
    search_max_results: int = 5
    discovery_max_parallel: int = 4
    discovery_max_leads: int = 3
    discovery_report_max_chars: int = 6_000
    discovery_lead_snippet_max_chars: int = 600
    discovery_engine: str = "builtin"
    deep_research_worker_url: str = "http://deep-research-worker:8200"
    deep_research_worker_timeout_seconds: int = 90
    deep_research_worker_response_max_bytes: int = 256_000
    deep_research_max_loops: int = 2
    work_items_max: int = 50
    eval_candidate_models: str = "agentorg-default,agentorg-challenger"
    eval_judge_model: str = "agentorg-reason"
    research_max_results: int = 5
    research_freshness_days: int = 30
    research_max_subqueries: int = 12
    research_min_support: float = 0.5
    research_max_rounds: int = 2
    research_max_fetches: int = 12
    research_extract_samples: int = 3
    research_schema_constrained: bool = True
    research_cove_enabled: bool = True
    research_autoroute: bool = True
    research_progress_dir: Path = Path("runtime/research")
    # Durable background-job spine (Slice 3B): long runs (research, paused signups) leave the
    # request thread. SQLite for durable records, a bounded thread pool for execution. Workers
    # are capped low because the single resident model on the 8 GB GPU serializes heavy work.
    jobs_dir: Path = Path("runtime/jobs")
    jobs_max_workers: int = 2
    jobs_busy_timeout_seconds: float = 5.0
    jobs_recent_limit: int = 50
    # Keep the jobs table bounded: terminal jobs beyond the newest N are pruned. Non-terminal
    # jobs are never pruned (restart recovery cleans those). Mirrors the audit log's retention.
    jobs_retention_max: int = 500

    @property
    def jobs_db_path(self) -> Path:
        return self.jobs_dir / "jobs.db"


def _int_env(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return int(value)


def _float_env(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _bool_env(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        host=os.getenv("ORG_CONTROL_HOST", "127.0.0.1"),
        port=_int_env("ORG_CONTROL_PORT", 8000),
        model_mode=os.getenv("ORG_CONTROL_MODEL_MODE", "stub"),
        default_model=os.getenv("ORG_CONTROL_DEFAULT_MODEL", "agentorg-default"),
        reason_model=os.getenv("ORG_CONTROL_REASON_MODEL", "agentorg-reason"),
        code_model=os.getenv("ORG_CONTROL_CODE_MODEL", "agentorg-code"),
        uncensored_model=os.getenv("ORG_CONTROL_UNCENSORED_MODEL", "agentorg-uncensored"),
        fast_router_model=os.getenv("ORG_CONTROL_FAST_ROUTER_MODEL", "agentorg-fast-router"),
        litellm_base_url=os.getenv("LITELLM_BASE_URL", "http://127.0.0.1:4000/v1"),
        litellm_api_key=os.getenv("LITELLM_API_KEY", "local-dev-placeholder"),
        org_control_gateway_token=os.getenv("ORG_CONTROL_GATEWAY_TOKEN", ""),
        human_approval_token=os.getenv("HUMAN_APPROVAL_TOKEN", ""),
        audit_dir=Path(os.getenv("AUDIT_DIR", "runtime/audit")),
        audit_retention_days=_int_env("AUDIT_RETENTION_DAYS", 30),
        action_dir=Path(os.getenv("ACTION_DIR", "runtime/actions")),
        memory_dir=Path(os.getenv("MEMORY_DIR", "runtime/memory")),
        daily_input_dir=Path(os.getenv("DAILY_INPUT_DIR", "runtime/daily-inputs")),
        maintenance_dir=Path(os.getenv("MAINTENANCE_DIR", "runtime/maintenance")),
        skill_drafts_dir=Path(os.getenv("SKILL_DRAFTS_DIR", "runtime/skill-drafts")),
        daily_content_max_chars=_int_env("DAILY_CONTENT_MAX_CHARS", 20_000),
        daily_context_max_chars=_int_env("DAILY_CONTEXT_MAX_CHARS", 8_000),
        daily_result_max_chars=_int_env("DAILY_RESULT_MAX_CHARS", 4_000),
        daily_max_urls=max(0, min(_int_env("DAILY_MAX_URLS", 3), 3)),
        memory_char_limit=_int_env("MEMORY_CHAR_LIMIT", 2200),
        user_memory_char_limit=_int_env("USER_MEMORY_CHAR_LIMIT", 1375),
        memory_history_turn_limit=_int_env("MEMORY_HISTORY_TURN_LIMIT", 4),
        memory_history_char_limit=_int_env("MEMORY_HISTORY_CHAR_LIMIT", 1800),
        memory_history_storage_turn_limit=_int_env("MEMORY_HISTORY_STORAGE_TURN_LIMIT", 200),
        browser_worker_url=os.getenv("BROWSER_WORKER_URL", "http://browser-worker:8100"),
        browser_worker_timeout_seconds=_int_env("BROWSER_WORKER_TIMEOUT_SECONDS", 45),
        browser_worker_response_max_bytes=_int_env("BROWSER_WORKER_RESPONSE_MAX_BYTES", 128_000),
        extract_clean_markdown_max_chars=_int_env("EXTRACT_CLEAN_MARKDOWN_MAX_CHARS", 45_000),
        search_provider_url=os.getenv("SEARCH_PROVIDER_URL", "http://searxng:8080"),
        search_timeout_seconds=_int_env("SEARCH_TIMEOUT_SECONDS", 20),
        search_response_max_bytes=_int_env("SEARCH_RESPONSE_MAX_BYTES", 192_000),
        search_max_results=_int_env("SEARCH_MAX_RESULTS", 5),
        discovery_max_parallel=_int_env("DISCOVERY_MAX_PARALLEL", 4),
        discovery_max_leads=_int_env("DISCOVERY_MAX_LEADS", 3),
        discovery_report_max_chars=_int_env("DISCOVERY_REPORT_MAX_CHARS", 6_000),
        discovery_lead_snippet_max_chars=_int_env("DISCOVERY_LEAD_SNIPPET_MAX_CHARS", 600),
        discovery_engine=os.getenv("DISCOVERY_ENGINE", "builtin"),
        deep_research_worker_url=os.getenv("DEEP_RESEARCH_WORKER_URL", "http://deep-research-worker:8200"),
        deep_research_worker_timeout_seconds=_int_env("DEEP_RESEARCH_WORKER_TIMEOUT_SECONDS", 90),
        deep_research_worker_response_max_bytes=_int_env("DEEP_RESEARCH_WORKER_RESPONSE_MAX_BYTES", 256_000),
        deep_research_max_loops=max(1, min(_int_env("DEEP_RESEARCH_MAX_LOOPS", 2), 4)),
        work_items_max=_int_env("WORK_ITEMS_MAX", 50),
        eval_candidate_models=os.getenv("ORG_CONTROL_EVAL_CANDIDATES", "agentorg-default,agentorg-challenger"),
        eval_judge_model=os.getenv("ORG_CONTROL_EVAL_JUDGE", "agentorg-reason"),
        research_max_results=max(1, min(_int_env("RESEARCH_MAX_RESULTS", 5), 20)),
        research_freshness_days=max(1, _int_env("RESEARCH_FRESHNESS_DAYS", 30)),
        research_max_subqueries=max(1, min(_int_env("RESEARCH_MAX_SUBQUERIES", 12), 64)),
        research_min_support=_float_env("RESEARCH_MIN_SUPPORT", 0.5),
        research_max_rounds=max(1, min(_int_env("RESEARCH_MAX_ROUNDS", 2), 5)),
        research_max_fetches=max(1, min(_int_env("RESEARCH_MAX_FETCHES", 12), 40)),
        research_extract_samples=max(1, min(_int_env("RESEARCH_EXTRACT_SAMPLES", 3), 7)),
        research_schema_constrained=_bool_env("RESEARCH_SCHEMA_CONSTRAINED", True),
        research_cove_enabled=_bool_env("RESEARCH_COVE_ENABLED", True),
        research_autoroute=_bool_env("ORG_CONTROL_RESEARCH_AUTOROUTE", True),
        research_progress_dir=Path(os.getenv("RESEARCH_PROGRESS_DIR", "runtime/research")),
        jobs_dir=Path(os.getenv("JOBS_DIR", "runtime/jobs")),
        jobs_max_workers=max(1, min(_int_env("JOBS_MAX_WORKERS", 2), 8)),
        jobs_busy_timeout_seconds=_float_env("JOBS_BUSY_TIMEOUT_SECONDS", 5.0),
        jobs_recent_limit=max(1, min(_int_env("JOBS_RECENT_LIMIT", 50), 500)),
        jobs_retention_max=max(50, min(_int_env("JOBS_RETENTION_MAX", 500), 50_000)),
    )
