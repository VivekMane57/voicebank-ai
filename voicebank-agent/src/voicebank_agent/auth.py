"""JWT auth for the demo gateway."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from .config import Settings, get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])
_bearer = HTTPBearer(auto_error=False)


class DemoLoginRequest(BaseModel):
    role: Literal["customer", "admin"] = "customer"


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: str
    role: str
    display_name: str


class Principal(BaseModel):
    user_id: str
    role: str


def create_access_token(user_id: str, role: str, settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
        "iss": "voicebank-agent",
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str, settings: Settings | None = None) -> Principal:
    settings = settings or get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer="voicebank-agent",
            options={"require": ["sub", "exp", "role"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token expired") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token") from exc
    return Principal(user_id=payload["sub"], role=payload["role"])


def get_current_principal(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    return decode_access_token(creds.credentials)


@router.post("/demo-login", response_model=TokenResponse)
def demo_login(body: DemoLoginRequest, settings: Settings = Depends(get_settings)) -> TokenResponse:
    if body.role == "customer":
        user_id, name = settings.demo_customer_user_id, "Vivek Mane"
    else:
        user_id, name = settings.demo_admin_user_id, "Bank Admin"
    return TokenResponse(
        access_token=create_access_token(user_id, body.role, settings),
        expires_in=settings.jwt_expire_minutes * 60,
        user_id=user_id,
        role=body.role,
        display_name=name,
    )