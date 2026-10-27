"""Authentication and protected Security Center backend APIs."""
from fastapi import APIRouter, Depends, Request

from app.config import Settings, get_settings
from app.dependencies.permissions import permissions_for
from app.dependencies.security import get_current_user, require_admin
from app.models.security_schemas import (
    LoginRequest,
    SafeUser,
    SecurityEvent,
    SecurityStatus,
    SecuritySummary,
    TokenResponse,
    UserRegistration,
)
from app.services import auth_service, rate_limit_service, security_logging_service

router = APIRouter(tags=["Security"])


def _safe(user: dict) -> SafeUser:
    return SafeUser(**auth_service._safe_user(user), permissions=permissions_for(user["role"]))


@router.post("/auth/register", response_model=SafeUser, status_code=201)
def register(request_data: UserRegistration, request: Request, settings: Settings = Depends(get_settings)) -> SafeUser:
    """Found a new organisation (you become its administrator) or join one with an invitation code."""
    if not rate_limit_service.check(request, "register", limit=10, window=3600, settings=settings):
        from fastapi import HTTPException
        raise HTTPException(status_code=429, detail="Registration rate limit exceeded.")
    if not (request_data.invite_code or "").strip() and not (request_data.organization_id or "").strip():
        from fastapi import HTTPException
        raise HTTPException(status_code=422, detail="Enter a new organisation ID, or an invitation code to join an existing organisation.")
    try:
        user = auth_service.register_public(request_data.email, request_data.password, request_data.organization_id, request_data.invite_code, settings)
    except (auth_service.OrganizationExistsError, auth_service.InvitationError) as exc:
        security_logging_service.record_event("REGISTRATION_BLOCKED", result="BLOCKED", reason=type(exc).__name__,
                                              metadata={"organization_id": request_data.organization_id}, request=request, settings=settings)
        raise
    security_logging_service.record_event("REGISTRATION_SUCCESS", result="ALLOWED", reason="user registered",
                                          metadata={"organization_id": user["organization_id"], "role": user["role"]}, request=request, settings=settings)
    return _safe(user)


@router.post("/auth/login", response_model=TokenResponse)
def login(request_data: LoginRequest, request: Request, settings: Settings = Depends(get_settings)) -> TokenResponse:
    if not rate_limit_service.check(request, "login", limit=10, window=300, settings=settings):
        from fastapi import HTTPException
        raise HTTPException(status_code=429, detail="Login rate limit exceeded.")
    try:
        user = auth_service.authenticate_user(request_data.email, request_data.password, settings)
        token, expires = auth_service.create_access_token(user, settings)
    except Exception:
        security_logging_service.record_event("LOGIN_FAILURE", result="BLOCKED", reason="invalid credentials or inactive user", request=request, settings=settings)
        raise
    security_logging_service.record_event("LOGIN_SUCCESS", result="ALLOWED", user=user, request=request, settings=settings)
    return TokenResponse(access_token=token, expires_in=expires, user=_safe(user))


@router.get("/auth/me", response_model=SafeUser)
def me(user=Depends(get_current_user)) -> SafeUser:
    return _safe(user)


@router.get("/security/status", response_model=SecurityStatus)
def security_status(user=Depends(get_current_user), settings: Settings = Depends(get_settings)) -> SecurityStatus:
    return SecurityStatus(authentication_enabled=bool(settings.SECURITY_ENFORCE_AUTH or settings.ENVIRONMENT.lower() == "production"), jwt_configured=bool(settings.JWT_SECRET_KEY), current_user=SafeUser(**auth_service._safe_user(user)), role=user.get("role"), organization_id=user.get("organization_id"))


@router.get("/security/events", response_model=list[SecurityEvent])
def security_events(user=Depends(require_admin), settings: Settings = Depends(get_settings)) -> list[SecurityEvent]:
    return [SecurityEvent(**event) for event in security_logging_service.list_events(settings)]


@router.get("/security/summary", response_model=SecuritySummary)
def security_summary(user=Depends(require_admin), settings: Settings = Depends(get_settings)) -> SecuritySummary:
    return SecuritySummary(**security_logging_service.summary(settings))
