"""Versioned source-registry validation and freshness checks for Phase 9E.3.

Freshness is a project review signal, not a legal effective-date conclusion.
The registry content itself must be populated from verified official sources.
"""
from __future__ import annotations

from datetime import date, timedelta
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


class RegistryValidationError(ValueError):
    pass


def _iso_date(value: Any, field: str, *, optional: bool = False) -> date | None:
    if value is None and optional:
        return None
    if not isinstance(value, str):
        raise RegistryValidationError(f"{field} must be an ISO date string" if not optional else f"{field} must be an ISO date or null")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise RegistryValidationError(f"{field} must be an ISO date") from exc
    if parsed.isoformat() != value:
        raise RegistryValidationError(f"{field} must use YYYY-MM-DD")
    return parsed


def validate_registry(registry: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(registry, dict):
        raise RegistryValidationError("registry root must be an object")
    if not isinstance(registry.get("registry_version"), str) or not registry["registry_version"].strip():
        raise RegistryValidationError("registry_version is required")
    if not isinstance(registry.get("as_of_date"), str):
        raise RegistryValidationError("as_of_date is required")
    as_of = _iso_date(registry["as_of_date"], "as_of_date")
    sources = registry.get("sources")
    rules = registry.get("rules")
    if not isinstance(sources, list) or not isinstance(rules, list):
        raise RegistryValidationError("sources and rules must be arrays")

    source_ids: set[str] = set()
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            raise RegistryValidationError(f"sources[{index}] must be an object")
        for field in ("source_id", "title", "issuer", "official_url", "last_verified_date", "source_revision", "scope_note", "currentness_note"):
            if not isinstance(source.get(field), str) or not source[field].strip():
                raise RegistryValidationError(f"sources[{index}].{field} is required")
        source_id = source["source_id"]
        if source_id in source_ids:
            raise RegistryValidationError(f"duplicate source_id: {source_id}")
        source_ids.add(source_id)
        parsed_url = urlparse(source["official_url"])
        if parsed_url.scheme != "https" or not parsed_url.netloc:
            raise RegistryValidationError(f"sources[{index}].official_url must be HTTPS")
        verified = _iso_date(source["last_verified_date"], f"sources[{index}].last_verified_date")
        effective_from = _iso_date(source.get("effective_from"), f"sources[{index}].effective_from", optional=True)
        effective_to = _iso_date(source.get("effective_to"), f"sources[{index}].effective_to", optional=True)
        if effective_from and effective_to and effective_to < effective_from:
            raise RegistryValidationError(f"sources[{index}] has effective_to before effective_from")
        if verified and as_of and verified > as_of:
            raise RegistryValidationError(f"sources[{index}].last_verified_date is after as_of_date")
        if not isinstance(source.get("provisions"), list):
            raise RegistryValidationError(f"sources[{index}].provisions must be an array; use [] when not verified")
        if source.get("verification_status") not in {"verified_official_source", "unverified_requires_review"}:
            raise RegistryValidationError(f"sources[{index}].verification_status is invalid")
        if not isinstance(source.get("manual_review_required"), bool):
            raise RegistryValidationError(f"sources[{index}].manual_review_required must be boolean")

    rule_ids: set[str] = set()
    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise RegistryValidationError(f"rules[{index}] must be an object")
        for field in (
            "rule_id", "description", "source_ids", "effective_from", "effective_to", "last_verified_date",
            "applicability_conditions", "required_inputs", "required_evidence", "implementation_status",
            "test_ids", "result_category", "severity", "uncertainty_note",
        ):
            if field not in rule:
                raise RegistryValidationError(f"rules[{index}].{field} is required")
        if rule["rule_id"] in rule_ids:
            raise RegistryValidationError(f"duplicate rule_id: {rule['rule_id']}")
        rule_ids.add(rule["rule_id"])
        if rule.get("implementation_status") not in {"reference_only", "implemented_experimental", "unverified_requires_review", "out_of_scope"}:
            raise RegistryValidationError(f"rules[{index}].implementation_status is invalid")
        linked_sources = rule.get("source_ids", [])
        if not isinstance(linked_sources, list) or any(source_id not in source_ids for source_id in linked_sources):
            raise RegistryValidationError(f"rules[{index}].source_ids must reference registered sources")
        effective_from = _iso_date(rule.get("effective_from"), f"rules[{index}].effective_from", optional=True)
        effective_to = _iso_date(rule.get("effective_to"), f"rules[{index}].effective_to", optional=True)
        verified = _iso_date(rule.get("last_verified_date"), f"rules[{index}].last_verified_date")
        if effective_from and effective_to and effective_to < effective_from:
            raise RegistryValidationError(f"rules[{index}] has effective_to before effective_from")
        if verified and as_of and verified > as_of:
            raise RegistryValidationError(f"rules[{index}].last_verified_date is after as_of_date")
        for field in ("applicability_conditions", "required_inputs", "required_evidence", "test_ids"):
            if not isinstance(rule.get(field), list):
                raise RegistryValidationError(f"rules[{index}].{field} must be an array")
        if rule.get("result_category") not in {
            "validation_failure", "potential_compliance_risk", "advisory_observation", "professional_judgment_required"
        }:
            raise RegistryValidationError(f"rules[{index}].result_category is invalid")
    return registry


def load_registry(path: str | Path) -> dict[str, Any]:
    try:
        registry = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RegistryValidationError(f"could not load registry ({type(exc).__name__})") from exc
    return validate_registry(registry)


def freshness_report(
    registry: dict[str, Any],
    *,
    as_of: date | None = None,
    review_after_days: int = 90,
) -> dict[str, Any]:
    """Flag unverified, stale, not-yet-effective, and expired source/rule entries."""
    registry = validate_registry(registry)
    if review_after_days < 0:
        raise ValueError("review_after_days must be non-negative")
    evaluation_date = as_of or date.today()
    source_status: dict[str, dict[str, Any]] = {}
    for source in registry["sources"]:
        verified = date.fromisoformat(source["last_verified_date"])
        effective_from = date.fromisoformat(source["effective_from"]) if source.get("effective_from") else None
        effective_to = date.fromisoformat(source["effective_to"]) if source.get("effective_to") else None
        reasons: list[str] = []
        if source["verification_status"] != "verified_official_source":
            reasons.append("source_not_verified")
        if evaluation_date - verified > timedelta(days=review_after_days):
            reasons.append("verification_review_age_exceeded")
        if source["manual_review_required"]:
            reasons.append("known_currency_or_scope_review_required")
        if effective_to and effective_to < evaluation_date:
            reasons.append("source_effective_period_expired")
        if effective_from and effective_from > evaluation_date:
            reasons.append("source_not_yet_effective")
        source_status[source["source_id"]] = {
            "status": "review_required" if reasons else "verified_within_review_window",
            "reasons": reasons,
            "last_verified_date": source["last_verified_date"],
            "source_revision": source["source_revision"],
        }

    rule_status: dict[str, dict[str, Any]] = {}
    for rule in registry["rules"]:
        reasons: list[str] = []
        if rule["implementation_status"] in {"unverified_requires_review", "out_of_scope"}:
            reasons.append(rule["implementation_status"])
        if evaluation_date - date.fromisoformat(rule["last_verified_date"]) > timedelta(days=review_after_days):
            reasons.append("rule_verification_review_age_exceeded")
        if rule.get("effective_to") and date.fromisoformat(rule["effective_to"]) < evaluation_date:
            reasons.append("rule_effective_period_expired")
        if rule.get("effective_from") and date.fromisoformat(rule["effective_from"]) > evaluation_date:
            reasons.append("rule_not_yet_effective")
        for source_id in rule.get("source_ids", []):
            if source_status[source_id]["status"] != "verified_within_review_window":
                reasons.append(f"source_requires_review:{source_id}")
        rule_status[rule["rule_id"]] = {
            "status": "review_required" if reasons else "eligible_for_applicability_assessment",
            "reasons": reasons,
            "implementation_status": rule["implementation_status"],
            "source_ids": rule.get("source_ids", []),
        }
    return {
        "registry_version": registry["registry_version"],
        "as_of_date": evaluation_date.isoformat(),
        "review_after_days_project_policy_only": review_after_days,
        "statutory_deadline_or_threshold": False,
        "sources": source_status,
        "rules": rule_status,
    }
