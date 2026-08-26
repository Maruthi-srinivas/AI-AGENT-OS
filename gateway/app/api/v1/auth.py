from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.db import get_db
from app.core.redis import redis
from app.core.security import (
    create_access_token,
    hash_password,
    hash_refresh_token,
    new_refresh_token,
    refresh_expiry,
    verify_password,
)
from app.models import AgentDefinition, AuditEvent, Session, Tenant, User
from app.schemas import LoginRequest, MeResponse, RefreshRequest, RegisterRequest, TokenResponse


async def rate_limit_auth(request: Request) -> None:
    forwarded = request.headers.get("x-forwarded-for")
    ip = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "unknown")
    key = f"rl:auth:{ip}"
    try:
        count = await redis.incr(key)
        if count == 1:
            await redis.expire(key, 60)
        if count > settings.auth_rate_limit_per_minute:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many auth attempts",
            )
    except HTTPException:
        raise
    except Exception:
        return


async def _issue_tokens(db: AsyncSession, user: User) -> TokenResponse:
    refresh = new_refresh_token()
    session = Session(
        user_id=user.id,
        refresh_token_hash=hash_refresh_token(refresh),
        expires_at=refresh_expiry(),
    )
    db.add(session)
    await db.commit()
    return TokenResponse(
        access_token=create_access_token(user_id=user.id, tenant_id=user.tenant_id),
        refresh_token=refresh,
    )


async def register(body: RegisterRequest, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    email = body.email.lower()
    tenant = Tenant(name=body.tenant_name or f"{email}'s workspace")
    user = User(tenant=tenant, email=email, password_hash=hash_password(body.password))
    db.add(tenant)
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered") from None
    db.add(
        AgentDefinition(
            tenant_id=tenant.id,
            user_id=user.id,
            name="default",
            config={
                "tools": ["fs.list", "github.get_file"],
                "nodes": {"memory": True, "rag": True, "tools": True, "critic": True},
            },
        )
    )
    db.add(
        AuditEvent(
            tenant_id=tenant.id,
            user_id=user.id,
            action="auth.register",
            data={"email": email},
        )
    )
    return await _issue_tokens(db, user)


async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    email = body.email.lower()
    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    db.add(
        AuditEvent(
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="auth.login",
            data={"email": email},
        )
    )
    return await _issue_tokens(db, user)


async def refresh(body: RefreshRequest, db: AsyncSession = Depends(get_db)) -> TokenResponse:
    token_hash = hash_refresh_token(body.refresh_token)
    result = await db.execute(
        select(Session)
        .options(selectinload(Session.user))
        .where(Session.refresh_token_hash == token_hash)
    )
    session = result.scalar_one_or_none()
    now = datetime.now(timezone.utc)
    if (
        session is None
        or session.revoked_at is not None
        or session.expires_at <= now
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")
    session.revoked_at = now
    await db.flush()
    return await _issue_tokens(db, session.user)


async def me(user: User = Depends(get_current_user)) -> MeResponse:
    return MeResponse(
        id=str(user.id),
        email=user.email,
        tenant_id=str(user.tenant_id),
        tenant_name=user.tenant.name,
    )
