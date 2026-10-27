"""Reusable security dependencies and organization ownership checks."""
from typing import Callable, Optional, Sequence

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.services import auth_service, security_logging_service

_bearer = HTTPBearer(auto_error=False)


def auth_enabled(settings: Settings) -> bool:
    return bool(settings.SECURITY_ENFORCE_AUTH or settings.ENVIRONMENT.lower() == "production")


def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    settings: Settings = Depends(get_settings),
):
    if not credentials:
        security_logging_service.record_event("AUTHENTICATION_FAILURE", result="BLOCKED", reason="missing bearer token", request=request)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    try:
        user = auth_service.decode_access_token(credentials.credentials, settings)
    except Exception as exc:
        security_logging_service.record_event("AUTHENTICATION_FAILURE", result="BLOCKED", reason="invalid or expired token", request=request)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired access token.") from exc
    request.state.user = user
    return user


def get_optional_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    settings: Settings = Depends(get_settings),
):
    if credentials:
        try:
            user = auth_service.decode_access_token(credentials.credentials, settings)
            request.state.user = user
            return user
        except Exception:
            security_logging_service.record_event("AUTHENTICATION_FAILURE", result="BLOCKED", reason="invalid optional bearer token", request=request)
            return None
    return None


def require_auth():
    return Depends(get_current_user)


def require_role(*roles: str) -> Callable:
    allowed = set(roles)
    def dependency(user=Depends(get_current_user)):
        if user.get("role") not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient role for this operation.")
        return user
    return dependency


def require_admin(user=Depends(get_current_user)):
    if user.get("role") != "ADMIN":
        raise HTTPException(status_code=403, detail="Administrator role required.")
    return user


def enforce_organization(resource_org: Optional[str], user: dict, request: Optional[Request] = None) -> None:
    if resource_org and resource_org != user.get("organization_id"):
        security_logging_service.record_event(
            "CROSS_ORGANIZATION_ACCESS_ATTEMPT", user=user, result="BLOCKED", reason="organization ownership mismatch", resource=request.url.path if request else None, request=request,
        )
        raise HTTPException(status_code=404, detail="Resource not found.")
