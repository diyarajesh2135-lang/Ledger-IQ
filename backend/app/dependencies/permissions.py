"""Central role → permission matrix. The server enforces it; the frontend only mirrors it.

Separation of duties: the preparer (ACCOUNTANT) brings data in and maps ledgers; the
auditor (CA_AUDITOR) decides on findings and approves policy limits; both can run
audits, respond to findings and export. Only ADMIN manages members and sees security data.
"""
from typing import Dict, FrozenSet, List

from fastapi import HTTPException, status

ADMIN, ACCOUNTANT, CA_AUDITOR = "ADMIN", "ACCOUNTANT", "CA_AUDITOR"

PERMISSIONS: Dict[str, FrozenSet[str]] = {
    "data.import": frozenset({ADMIN, ACCOUNTANT}),            # imports, invoices, GST files, demo seed, legacy upload
    "audit.manage": frozenset({ADMIN, ACCOUNTANT, CA_AUDITOR}),  # create, rename, re-scope, archive audits
    "audit.run": frozenset({ADMIN, ACCOUNTANT, CA_AUDITOR}),
    "finding.respond": frozenset({ADMIN, ACCOUNTANT, CA_AUDITOR}),  # comments and corrective actions
    "finding.decide": frozenset({ADMIN, CA_AUDITOR}),          # confirm, dismiss, mark reviewed, reopen, …
    "ledger.edit": frozenset({ADMIN, ACCOUNTANT}),
    "policy.upload": frozenset({ADMIN, ACCOUNTANT, CA_AUDITOR}),  # add documents, re-run extraction
    "policy.approve": frozenset({ADMIN, CA_AUDITOR}),          # approve/reject/revise rules, delete documents
    "report.export": frozenset({ADMIN, ACCOUNTANT, CA_AUDITOR}),
    "members.manage": frozenset({ADMIN}),
    "security.view": frozenset({ADMIN}),
}

# Review actions that only record a response; every other action is a decision.
RESPONSE_ACTIONS = frozenset({"comment", "corrective_action"})


def has_permission(user: dict, permission: str) -> bool:
    return user.get("role") in PERMISSIONS[permission]


def require(user: dict, permission: str, detail: str = "Your role does not allow this action.") -> None:
    if not has_permission(user, permission):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def permissions_for(role: str) -> List[str]:
    return sorted(name for name, roles in PERMISSIONS.items() if role in roles)
