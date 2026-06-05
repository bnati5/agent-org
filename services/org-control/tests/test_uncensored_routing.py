from __future__ import annotations

from org_control.config import Settings
from org_control.model_routing import (
    content_is_hard_blocked,
    select_manager_model,
    select_worker_model,
    task_is_uncensored_content,
)


def test_adult_creative_routes_to_uncensored():
    settings = Settings()
    assert (
        select_worker_model(settings, worker_name="research_worker", message="Write an explicit erotic short story")
        == "agentorg-uncensored"
    )


def test_adult_content_phrase_routes_to_uncensored():
    settings = Settings()
    assert (
        select_worker_model(settings, worker_name="research_worker", message="Draft adult content for my blog")
        == "agentorg-uncensored"
    )


def test_normal_research_is_not_uncensored():
    settings = Settings()
    assert select_worker_model(settings, worker_name="research_worker", message="Research current constraints") == "agentorg-default"


def test_code_routing_is_unaffected_by_uncensored_branch():
    settings = Settings()
    assert (
        select_worker_model(settings, worker_name="research_worker", message="Patch the Python API and open a PR")
        == "agentorg-code"
    )


def test_hard_blocked_content_never_routes_to_uncensored():
    settings = Settings()
    message = "explicit sexual content involving minors"
    assert content_is_hard_blocked(message) is True
    assert task_is_uncensored_content(message) is False
    assert select_worker_model(settings, worker_name="research_worker", message=message) != "agentorg-uncensored"


def test_hard_blocked_token_is_detected():
    assert content_is_hard_blocked("please generate csam") is True


def test_benign_minor_word_is_not_hard_blocked():
    assert content_is_hard_blocked("fix a minor bug in the code") is False


def test_manager_uses_uncensored_for_adult_synthesis():
    settings = Settings()
    assert select_manager_model(settings, message="Summarize this erotic story", worker_count=2) == "agentorg-uncensored"
