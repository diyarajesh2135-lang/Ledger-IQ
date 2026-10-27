"""Versions that change audit output. Any change here invalidates cached results.

Bump the relevant version whenever behaviour changes:
  RULESET_VERSION        — rule logic or thresholds in rules.py
  ENGINE_VERSION         — pipeline / evidence assembly / scoring changes
  RESULT_SCHEMA_VERSION  — shape of the stored result
  PROMPT_VERSIONS        — wording or schema of an LLM prompt
  REPORT_TEMPLATE_VERSION — PDF layout (re-renders reports only, never re-runs audits)
"""
ENGINE_VERSION = "2.1.0"
RULESET_VERSION = "2026.10.4"  # .4: R-INV-03 duplicate scoring (normalised numbers, GSTIN rule, best-candidate fix)
RESULT_SCHEMA_VERSION = "2"
PROMPT_VERSIONS = {
    # v2: untrusted text is sanitised and "</" is escaped inside <data> blocks.
    "policy_scope": "policy-scope.v2",
    "summary": "executive-summary.v2",
    "assistant": "assistant-answer.v2",
}
REPORT_TEMPLATE_VERSION = "report.v3"
# Shape of a saved report snapshot (the frozen view a report is rendered from).
REPORT_SNAPSHOT_VERSION = "snapshot.v1"
