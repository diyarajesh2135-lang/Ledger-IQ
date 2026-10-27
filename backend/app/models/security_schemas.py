"""Security and authentication API contracts."""
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class UserRole(str, Enum):
    ADMIN = "ADMIN"
    ACCOUNTANT = "ACCOUNTANT"
    CA_AUDITOR = "CA_AUDITOR"


class UserRegistration(BaseModel):
    """Public sign-up. There is deliberately no role field: the server assigns the role
    (founder of a new organisation → ADMIN; invitee → the invited role). Unknown fields
    such as a legacy ``role`` are ignored."""
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=12, max_length=256)
    organization_id: Optional[str] = Field(default=None, max_length=128)
    invite_code: Optional[str] = Field(default=None, max_length=200)


class InvitationCreate(BaseModel):
    role: UserRole
    email: Optional[str] = Field(default=None, max_length=320)
    expires_in_days: int = Field(default=7, ge=1, le=30)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class SafeUser(BaseModel):
    user_id: str
    email: str
    organization_id: str
    role: UserRole
    is_active: bool
    created_at: datetime
    permissions: List[str] = Field(default_factory=list)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: SafeUser


class SecurityEvent(BaseModel):
    event_id: str
    timestamp: datetime
    event_type: str
    user_id: Optional[str] = None
    organization_id: Optional[str] = None
    request_id: Optional[str] = None
    resource: Optional[str] = None
    result: str
    reason: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class SecurityStatus(BaseModel):
    authentication_enabled: bool
    jwt_configured: bool
    current_user: Optional[SafeUser] = None
    role: Optional[UserRole] = None
    organization_id: Optional[str] = None


class SecuritySummary(BaseModel):
    total_events: int
    event_counts: Dict[str, int] = Field(default_factory=dict)
    blocked_attempts: int
    failed_authentication_count: int
    rate_limit_events: int
    prompt_injection_events: int
    recent_events: List[SecurityEvent] = Field(default_factory=list)
