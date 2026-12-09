from datetime import datetime, timezone
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session
from backend.config import settings
from backend.database import get_db
from backend.models import RefreshToken, User
from backend.schemas import TokenResponse, UserLogin, UserRegister, UserResponse
from backend.security import (
    create_access_token,
    generate_refresh_token,
    get_current_user,
    hash_password,
    hash_token,
    require_admin,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_refresh_cookie(response: Response, raw_token: str) -> None:
    response.set_cookie(
        key="refresh_token",
        value=raw_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.refresh_token_expire_days * 24 * 60 * 60,
        path="/auth",
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register_user(payload: UserRegister, response: Response, db: Session = Depends(get_db)):
    normalized_email = payload.email.lower().strip()
    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    new_user = User(
        email=normalized_email,
        full_name=payload.full_name.strip(),
        hashed_password=hash_password(payload.password),
        role="user",
    )
    db.add(new_user)
    db.flush()  # Populates new_user.id before creating refresh token

    raw_refresh, token_digest, expires_at = generate_refresh_token()
    db.add(RefreshToken(token_hash=token_digest, user_id=new_user.id, expires_at=expires_at))
    db.commit()
    db.refresh(new_user)

    _set_refresh_cookie(response, raw_refresh)
    access_token = create_access_token(new_user.id, new_user.role)
    return TokenResponse(access_token=access_token, user=UserResponse.model_validate(new_user))


@router.post("/login", response_model=TokenResponse)
def login_user(payload: UserLogin, response: Response, db: Session = Depends(get_db)):
    normalized_email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == normalized_email).first()

    # Generic error message prevents user enumeration attacks
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated.",
        )

    raw_refresh, token_digest, expires_at = generate_refresh_token()
    db.add(RefreshToken(token_hash=token_digest, user_id=user.id, expires_at=expires_at))
    db.commit()

    _set_refresh_cookie(response, raw_refresh)
    access_token = create_access_token(user.id, user.role)
    return TokenResponse(access_token=access_token, user=UserResponse.model_validate(user))


@router.post("/refresh", response_model=TokenResponse)
def refresh_access_token(
    response: Response,
    refresh_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
):
    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing refresh token.")

    token_digest = hash_token(refresh_token)
    stored_token = db.query(RefreshToken).filter(RefreshToken.token_hash == token_digest).first()

    if not stored_token or stored_token.revoked:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked refresh token.")

    expires_at = stored_token.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)

    if expires_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token has expired.")

    user = stored_token.user
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account inactive.")

    # Rotate refresh token: revoke the old token and issue a fresh pair
    stored_token.revoked = True
    new_raw_refresh, new_digest, new_expires_at = generate_refresh_token()
    db.add(RefreshToken(token_hash=new_digest, user_id=user.id, expires_at=new_expires_at))
    db.commit()

    _set_refresh_cookie(response, new_raw_refresh)
    access_token = create_access_token(user.id, user.role)
    return TokenResponse(access_token=access_token, user=UserResponse.model_validate(user))


@router.post("/logout")
def logout_user(
    response: Response,
    refresh_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
):
    if refresh_token:
        token_digest = hash_token(refresh_token)
        stored_token = db.query(RefreshToken).filter(RefreshToken.token_hash == token_digest).first()
        if stored_token:
            stored_token.revoked = True
            db.commit()

    response.delete_cookie(key="refresh_token", path="/auth")
    return {"message": "Successfully logged out."}


@router.get("/me", response_model=UserResponse)
def read_current_profile(current_user: User = Depends(get_current_user)):
    return current_user


@router.get("/admin/users", response_model=list[UserResponse])
def list_all_users(
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    return db.query(User).order_by(User.id.asc()).all()