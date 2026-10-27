"""Ask LedgerIQ: conversations grounded in the organisation's records."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.assistant import service
from app.audit import workspace
from app.audit.jobs import get_jobs
from app.audit.models import AssistantAsk
from app.config import Settings, get_settings
from app.dependencies.security import get_current_user
from app.services import rate_limit_service

router = APIRouter(prefix="/assistant", tags=["Assistant"])


@router.get("/suggestions", summary="Suggested questions for the current page")
def suggestions(page: Optional[str] = Query(default=None, max_length=40), finding: bool = False, user=Depends(get_current_user)) -> List[str]:
    return service.suggestions(page, finding)


@router.get("/conversations", summary="Your recent conversations")
def conversations(audit_id: Optional[str] = None, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> List[Dict[str, Any]]:
    return workspace.list_conversations(settings, user["organization_id"], user["user_id"], audit_id)


@router.get("/conversations/{conversation_id}", summary="A conversation with its messages")
def conversation(conversation_id: str, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    try:
        return workspace.get_conversation(settings, conversation_id, user["organization_id"], user["user_id"])
    except workspace.WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc


@router.post("/ask", summary="Ask a question about your audits, transactions, policies or invoices")
def ask(body: AssistantAsk, request: Request, user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> Dict[str, Any]:
    if not rate_limit_service.check(request, "assistant", limit=30, window=60, settings=settings):
        raise HTTPException(status_code=429, detail="Too many questions in a short time. Wait a moment and try again.")
    org, uid = user["organization_id"], user["user_id"]
    try:
        if body.conversation_id:
            conv = workspace.get_conversation(settings, body.conversation_id, org, uid)
        else:
            if body.audit_id:
                workspace.get_audit(settings, body.audit_id, org)
            conv = workspace.create_conversation(settings, org, uid, body.audit_id, None)
        history = [{"role": m["role"], "content": m["content"]} for m in conv.get("messages", [])]
        result = service.answer(settings, get_jobs(settings).provider_factory(), user, message=body.message, page=body.page,
                                audit_id=body.audit_id or conv.get("audit_id"), finding_id=body.finding_id, row_id=body.row_id, history=history)
    except workspace.WorkspaceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    except service.AssistantError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    user_msg = workspace.add_message(settings, conv["conversation_id"], "user", body.message,
                                     {"page": body.page, "audit_id": body.audit_id, "finding_id": body.finding_id, "row_id": body.row_id},
                                     title=body.message[:80])
    reply = workspace.add_message(settings, conv["conversation_id"], "assistant", result["answer"], result)
    return {"conversation_id": conv["conversation_id"], "user_message": user_msg, "message": reply}
