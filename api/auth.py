"""
api/auth.py
===========
JWT-based authentication with Role-Based Access Control.
Roles: super_admin (full system access), tenant_user (tenant-scoped).

CONSTANT — do not modify for business customization.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import datetime, timedelta
from typing import Any, Optional

import bcrypt
import structlog
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import ExpiredSignatureError, JWTError, jwt
from jose.exceptions import JWKError, JOSEError
from pydantic import BaseModel

try:
    from dotenv import load_dotenv
    load_dotenv(override=False)
except ImportError:
    pass

log = structlog.get_logger()

# Config

_DEV_SECRET_DEFAULTS = {
    "",
    "isolate-dev-secret-change-in-production",
    "dev_secret_key_change_in_production",
    "changeme",
    "secret",
}
_RAW_SECRET_KEY = os.getenv("SECRET_KEY", "").strip()
_ENV_NAME = os.getenv("ENVIRONMENT", "development").strip().lower()
import sys as _sys
_IS_TEST_ENV = ("pytest" in _sys.modules) or bool(os.getenv("PYTEST_CURRENT_TEST") or os.getenv("TESTING") == "1")
if _ENV_NAME != "development" and not _IS_TEST_ENV and _RAW_SECRET_KEY in _DEV_SECRET_DEFAULTS:
    raise RuntimeError(
        "SECRET_KEY must be set to a strong, non-default secret in non-development environments."
    )
SECRET_KEY = _RAW_SECRET_KEY or "isolate-dev-secret-change-in-production"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "1440"))  # 24h

def get_supabase_jwt_secret() -> str:
    raw_secret = os.getenv("SUPABASE_JWT_SECRET", "")
    return raw_secret if (raw_secret and not raw_secret.startswith("YOUR_")) else SECRET_KEY

security = HTTPBearer()


# Pydantic Models

_EMAIL_FORMAT_RE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]{2,}$")
_UUID_LIKE_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
_SYSTEM_ACTOR_IDS = {"webhook", "system", "event_detector", "startup_demo", "scheduler", "cron"}


def is_valid_email_format(email: Optional[str]) -> bool:
    """Return True if email has a valid basic RFC-like local@domain.tld structure."""
    if not email or not isinstance(email, str):
        return False
    return bool(_EMAIL_FORMAT_RE.match(email.strip()))


def is_synthetic_email(email: Optional[str], user_id: Optional[str] = None) -> bool:
    """
    Detect synthetic, fallback, or non-routable system email addresses that must
    never be persisted as verified human initiator emails or used for AER delivery.
    """
    if not email or not isinstance(email, str):
        return True
    clean = email.strip().lower()
    if not is_valid_email_format(clean):
        return True

    local, domain = clean.rsplit("@", 1)
    if domain.endswith(".local") or domain.endswith(".internal") or domain.endswith(".invalid"):
        return True

    if user_id:
        uid_clean = str(user_id).strip().lower()
        if uid_clean in _SYSTEM_ACTOR_IDS:
            return True
        if clean == f"{uid_clean}@smbflow.com":
            return True

    if domain == "smbflow.com" and (_UUID_LIKE_RE.match(local) or local in _SYSTEM_ACTOR_IDS):
        return True

    if local in _SYSTEM_ACTOR_IDS and domain in ("smbflow.com", "isolate.io"):
        return True

    return False


def _extract_email_claims(
    payload: dict,
    user_id: str,
    online_user: bool = False,
) -> tuple[str, bool, Optional[str]]:
    """
    Extract display email, verification flag, and verified email from JWT or
    Supabase /auth/v1/user payload without promoting synthetic or unverified emails.

    Requires explicit trusted verification evidence; missing email_verified
    claims never default to verified, and user_metadata is never trusted.
    """
    raw_email = (payload.get("email") or "").strip()
    if not raw_email or is_synthetic_email(raw_email, user_id):
        return (raw_email or f"{user_id}@smbflow.com"), False, None

    if payload.get("email_verified") is False:
        return raw_email, False, None

    if online_user:
        confirmed = bool(payload.get("email_confirmed_at") or payload.get("confirmed_at"))
        if not confirmed:
            return raw_email, False, None
        return raw_email, True, raw_email

    app_meta = payload.get("app_metadata")
    explicit_verified = (
        payload.get("email_verified") is True
        or bool(payload.get("email_confirmed_at") or payload.get("confirmed_at"))
        or (isinstance(app_meta, dict) and app_meta.get("email_verified") is True)
    )
    if not explicit_verified:
        return raw_email, False, None

    return raw_email, True, raw_email


def resolve_verified_email(
    user: Optional["TokenData"],
    fallback_email: Optional[str] = None,
) -> Optional[str]:
    """
    Return a verified, non-synthetic initiator email or None.
    Never returns synthetic fallback emails, system-actor addresses, or
    unverified fallback_email arguments.
    """
    _ = fallback_email
    if user is None:
        return None
    uid = (user.user_id or "").strip().lower()
    if uid in _SYSTEM_ACTOR_IDS:
        return None
    if user.email_verified is not True:
        return None
    if user.verified_email and not is_synthetic_email(user.verified_email, user.user_id):
        return user.verified_email.strip()
    if user.email and not is_synthetic_email(user.email, user.user_id):
        return user.email.strip()
    return None


class TokenData(BaseModel):
    user_id: str
    email: str
    role: str
    tenant_id: Optional[str] = None
    organization_id: Optional[str] = None
    full_name: Optional[str] = None
    email_verified: bool = False
    verified_email: Optional[str] = None

    def model_post_init(self, __context: Any) -> None:
        if not self.organization_id and self.tenant_id:
            self.organization_id = self.tenant_id
        elif not self.tenant_id and self.organization_id:
            self.tenant_id = self.organization_id

        # Never promote an explicit or absent email_verified=False to True.
        if self.email_verified is not True:
            self.email_verified = False
            self.verified_email = None
            return

        candidate = (self.verified_email or self.email or "").strip()
        if not candidate or is_synthetic_email(candidate, self.user_id):
            self.email_verified = False
            self.verified_email = None
        else:
            self.verified_email = candidate



class UserInDB(BaseModel):
    id: str
    email: str
    full_name: Optional[str]
    role: str
    tenant_id: Optional[str]
    is_active: bool


class LoginRequest(BaseModel):
    email: str
    password: str


class SignupRequest(BaseModel):
    email: str
    password: str
    full_name: Optional[str] = None
    tenant_name: Optional[str] = None   # Creates tenant if provided
    industry: Optional[str] = "saas"
    website: Optional[str] = None
    company_size: Optional[str] = None
    company_description: Optional[str] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict


# Password helpers
#
# Uses the ``bcrypt`` library directly rather than passlib's CryptContext.
# passlib 1.7.4 performs a backend self-probe on first use that is incompatible
# with bcrypt >= 4.1 (it reads ``bcrypt.__about__`` and hashes a >72-byte probe
# string), which raises at import/verify time under bcrypt 5.x. Calling bcrypt
# directly preserves identical semantics: the same 2b/2a/2y hashes verify, the
# same 72-byte truncation is applied, and the default work factor (12 rounds) is
# unchanged. Existing stored hashes remain valid; no credential is weakened.

# bcrypt operates on the first 72 bytes of the UTF-8 encoded password; longer
# inputs are truncated (this matches passlib's prior behavior exactly).
_BCRYPT_MAX_BYTES = 72


def _to_bcrypt_bytes(password: str) -> bytes:
    return password.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_to_bcrypt_bytes(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(_to_bcrypt_bytes(plain), hashed.encode("utf-8"))
    except ValueError:
        # Malformed / unrecognized stored hash — treat as non-match, not a 500.
        return False


# Token helpers

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode["exp"] = expire
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


ASYMMETRIC_ALGORITHMS = {"ES256", "RS256", "ES384", "ES512", "RS384", "RS512", "EdDSA"}
SYMMETRIC_ALGORITHMS = {"HS256", "HS384", "HS512"}

_jwks_cache: dict[str, Any] = {"keys": None, "fetched_at": 0}


def get_supabase_jwks(force_refresh: bool = False) -> Optional[dict]:
    """
    Fetch and cache Supabase Auth JWKS public keys with safe TTL and key rotation support.
    """
    import time
    now = time.time()
    if not force_refresh and _jwks_cache["keys"] and (now - _jwks_cache["fetched_at"] < 3600):
        return _jwks_cache["keys"]

    supabase_url = os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL")
    if not supabase_url:
        return None
    url = f"{supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "SMBFlow-Auth"})
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8"))
                _jwks_cache["keys"] = data
                _jwks_cache["fetched_at"] = now
                return data
    except Exception as e:
        log.warning("Failed to fetch Supabase JWKS", error=str(e))
    return _jwks_cache.get("keys")


def _verify_supabase_jwks(token: str, header: dict) -> Optional[dict]:
    """
    Cryptographically verify Supabase Auth asymmetric JWT signature (ES256, RS256, etc.) using JWKS.
    Strictly verifies algorithm, key ID, key type, issuer, and expiration.
    """
    alg = header.get("alg")
    if not alg or alg not in ASYMMETRIC_ALGORITHMS:
        return None

    kid = header.get("kid")
    jwks = get_supabase_jwks()
    if not jwks or "keys" not in jwks:
        return None

    target_key = None
    if kid:
        for k in jwks.get("keys", []):
            if k.get("kid") == kid:
                target_key = k
                break
        # Key rotation handling: if kid not found, force refresh JWKS once
        if not target_key:
            jwks = get_supabase_jwks(force_refresh=True)
            if jwks and "keys" in jwks:
                for k in jwks.get("keys", []):
                    if k.get("kid") == kid:
                        target_key = k
                        break

    # If no kid or still not found, match key by algorithm and key type
    if not target_key and jwks and "keys" in jwks:
        for k in jwks.get("keys", []):
            k_alg = k.get("alg")
            k_kty = k.get("kty")
            if k_alg == alg:
                target_key = k
                break
            if alg.startswith("ES") and k_kty == "EC":
                target_key = k
                break
            if alg.startswith("RS") and k_kty == "RSA":
                target_key = k
                break

    if not target_key:
        log.warning("No matching key found in Supabase JWKS for token", alg=alg, kid=kid)
        return None

    # Strict key type check against algorithm
    kty = target_key.get("kty")
    if alg.startswith("ES") and kty != "EC":
        log.warning("Key type mismatch for ES algorithm", alg=alg, kty=kty)
        return None
    if alg.startswith("RS") and kty != "RSA":
        log.warning("Key type mismatch for RS algorithm", alg=alg, kty=kty)
        return None

    try:
        from jose import jwk
        key_obj = jwk.construct(target_key, alg)

        supabase_url = os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL")
        expected_iss = f"{supabase_url.rstrip('/')}/auth/v1" if supabase_url else None

        payload = jwt.decode(
            token,
            key_obj,
            algorithms=[alg],
            options={"verify_aud": False},
        )
        if expected_iss and payload.get("iss") and payload.get("iss") != expected_iss:
            log.warning("JWT issuer mismatch", expected=expected_iss, received=payload.get("iss"))
            return None
        return payload
    except ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as e:
        log.debug("Supabase JWKS signature verification failed", error=str(e), alg=alg)
        return None


def _verify_supabase_token_online(token: str) -> Optional[dict]:
    """
    Cryptographically validates a Supabase Auth Bearer token by querying the
    Supabase Auth server API endpoint (/auth/v1/user).
    
    The Supabase Auth server verifies the JWT signature and expiration against
    its internal signing keys. Returns the authenticated user object if valid,
    or None if the token is invalid, forged, or expired.
    """
    supabase_url = os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_ANON_KEY") or os.getenv("VITE_SUPABASE_ANON_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    if not supabase_url or not supabase_key:
        return None
    url = f"{supabase_url.rstrip('/')}/auth/v1/user"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "apikey": supabase_key,
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            if resp.status == 200:
                return json.loads(resp.read().decode("utf-8"))
    except Exception:
        pass
    return None


def _build_token_data_from_claims(
    payload: dict,
    user_id: str,
    online_user: bool = False,
) -> TokenData:
    """
    Build TokenData from verified JWT or /auth/v1/user claims.
    Never trusts user-editable `user_metadata` for `role` or `organization_id`/`tenant_id`.
    """
    email, email_verified, verified_email = _extract_email_claims(
        payload, str(user_id), online_user=online_user
    )
    app_meta = payload.get("app_metadata") if isinstance(payload.get("app_metadata"), dict) else {}
    user_meta = payload.get("user_metadata") if isinstance(payload.get("user_metadata"), dict) else {}

    role = payload.get("role") or app_meta.get("role") or "org_user"
    if role == "super_admin":
        role = "platform_admin"
    elif role in ("tenant_user", "authenticated"):
        role = "org_user"

    org_id = (
        payload.get("organization_id")
        or payload.get("tenant_id")
        or app_meta.get("organization_id")
        or app_meta.get("tenant_id")
    )
    full_name = payload.get("full_name") or user_meta.get("full_name") or user_meta.get("name")
    return TokenData(
        user_id=str(user_id),
        email=email,
        role=role,
        organization_id=str(org_id) if org_id else None,
        tenant_id=str(org_id) if org_id else None,
        full_name=full_name,
        email_verified=email_verified,
        verified_email=verified_email,
    )


async def _verify_supabase_token_online_async(token: str) -> Optional[dict]:
    """Non-blocking async validation against Supabase /auth/v1/user."""
    supabase_url = os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL")
    supabase_key = (
        os.getenv("SUPABASE_ANON_KEY")
        or os.getenv("VITE_SUPABASE_ANON_KEY")
        or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    )
    if not supabase_url or not supabase_key:
        return None
    url = f"{supabase_url.rstrip('/')}/auth/v1/user"
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                url,
                headers={"Authorization": f"Bearer {token}", "apikey": supabase_key},
            )
            if resp.status_code == 200:
                return resp.json()
    except Exception:
        pass
    return None


async def get_supabase_jwks_async(force_refresh: bool = False) -> Optional[dict]:
    """Non-blocking async JWKS fetch with 1h cache."""
    import time
    now = time.time()
    if not force_refresh and _jwks_cache["keys"] and (now - _jwks_cache["fetched_at"] < 3600):
        return _jwks_cache["keys"]

    supabase_url = os.getenv("SUPABASE_URL") or os.getenv("VITE_SUPABASE_URL")
    if not supabase_url:
        return None
    url = f"{supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
    try:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(url, headers={"User-Agent": "SMBFlow-Auth"})
            if resp.status_code == 200:
                data = resp.json()
                _jwks_cache["keys"] = data
                _jwks_cache["fetched_at"] = now
                return data
    except Exception as e:
        log.warning("Failed to fetch Supabase JWKS (async)", error=str(e))
    return _jwks_cache.get("keys")


async def decode_token_async(token: str) -> TokenData:
    """Async version of decode_token that avoids blocking the event loop on JWKS/online checks."""
    try:
        header = jwt.get_unverified_header(token)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed or invalid token header",
            headers={"WWW-Authenticate": "Bearer"},
        )
    alg = header.get("alg")
    if not alg:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing algorithm in token header",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if alg in ASYMMETRIC_ALGORITHMS:
        await get_supabase_jwks_async()
        payload = _verify_supabase_jwks(token, header)
        if payload:
            user_id = payload.get("sub") or payload.get("user_id")
            if not user_id:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token subject missing", headers={"WWW-Authenticate": "Bearer"})
            tok = _build_token_data_from_claims(payload, str(user_id), online_user=False)
            if not tok.email_verified and payload.get("email_verified") is not False:
                online_user_data = await _verify_supabase_token_online_async(token)
                if online_user_data and str(online_user_data.get("id") or "") == str(user_id):
                    tok = _build_token_data_from_claims(online_user_data, str(user_id), online_user=True)
            return tok

        user_data = await _verify_supabase_token_online_async(token)
        if user_data and user_data.get("id"):
            return _build_token_data_from_claims(user_data, str(user_data["id"]), online_user=True)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid asymmetric token or signature", headers={"WWW-Authenticate": "Bearer"})

    if alg in SYMMETRIC_ALGORITHMS:
        # Try local/Supabase HMAC verification first (pure CPU, non-blocking)
        try:
            return decode_token(token)
        except HTTPException:
            user_data = await _verify_supabase_token_online_async(token)
            if user_data and user_data.get("id"):
                return _build_token_data_from_claims(user_data, str(user_data["id"]), online_user=True)
            raise

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=f"Unsupported token signing algorithm: {alg}",
        headers={"WWW-Authenticate": "Bearer"},
    )


def decode_token(token: str) -> TokenData:
    """
    Strictly verifies and decodes a Bearer JWT access token.
    
    Verification hierarchy (ALL require cryptographic proof):
    1. Distinguish algorithm type from token header:
       - Asymmetric (ES256, RS256): Supabase JWKS public key verification
       - Symmetric (HS256): SMBFlow SECRET_KEY & SUPABASE_JWT_SECRET verification
    2. Fallback to Supabase Auth API (/auth/v1/user) online verification
    
    Unverified claims are NEVER accepted. Invalid or forged tokens return HTTP 401.
    """
    try:
        header = jwt.get_unverified_header(token)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed or invalid token header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    alg = header.get("alg")
    if not alg:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing algorithm in token header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 1. Asymmetric Tokens (Supabase Auth ES256 / RS256)
    if alg in ASYMMETRIC_ALGORITHMS:
        payload = _verify_supabase_jwks(token, header)
        if payload:
            user_id = payload.get("sub") or payload.get("user_id")
            if not user_id:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token subject missing",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            tok = _build_token_data_from_claims(payload, str(user_id), online_user=False)
            if not tok.email_verified and payload.get("email_verified") is not False:
                online_user_data = _verify_supabase_token_online(token)
                if online_user_data and str(online_user_data.get("id") or "") == str(user_id):
                    tok = _build_token_data_from_claims(online_user_data, str(user_id), online_user=True)
            return tok


        # Online validation fallback for asymmetric token
        user_data = _verify_supabase_token_online(token)
        if user_data and user_data.get("id"):
            return _build_token_data_from_claims(user_data, str(user_data["id"]), online_user=True)

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid asymmetric token or signature",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 2. Symmetric Tokens (Local session HS256 / Supabase secret HS256)
    if alg in SYMMETRIC_ALGORITHMS:
        payload = None
        # Attempt 1: Verify using local SECRET_KEY
        try:
            payload = jwt.decode(token, SECRET_KEY, algorithms=[alg], options={"verify_aud": False})
        except ExpiredSignatureError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has expired",
                headers={"WWW-Authenticate": "Bearer"},
            )
        except (JWTError, JWKError, JOSEError, Exception):
            pass

        # Attempt 2: Verify using SUPABASE_JWT_SECRET if distinct
        if not payload:
            supa_secret = get_supabase_jwt_secret()
            if supa_secret and supa_secret != SECRET_KEY:
                # 2a: Try raw secret string
                try:
                    payload = jwt.decode(token, supa_secret, algorithms=[alg], options={"verify_aud": False})
                except ExpiredSignatureError:
                    raise HTTPException(
                        status_code=status.HTTP_401_UNAUTHORIZED,
                        detail="Token has expired",
                        headers={"WWW-Authenticate": "Bearer"},
                    )
                except (JWTError, JWKError, JOSEError, Exception):
                    pass

                # 2b: Try base64-decoded binary secret (Supabase standard HMAC key format)
                if not payload:
                    try:
                        import base64
                        decoded_secret_bytes = base64.b64decode(supa_secret)
                        payload = jwt.decode(token, decoded_secret_bytes, algorithms=[alg], options={"verify_aud": False})
                    except ExpiredSignatureError:
                        raise HTTPException(
                            status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="Token has expired",
                            headers={"WWW-Authenticate": "Bearer"},
                        )
                    except (JWTError, JWKError, JOSEError, Exception):
                        pass

        # Attempt 3: If payload successfully verified, build TokenData
        if payload:
            user_id = payload.get("sub") or payload.get("user_id")
            if not user_id:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token subject missing",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return _build_token_data_from_claims(payload, str(user_id), online_user=False)

        # Attempt 4: Online validation fallback against Supabase Auth API
        user_data = _verify_supabase_token_online(token)
        if user_data and user_data.get("id"):
            return _build_token_data_from_claims(user_data, str(user_data["id"]), online_user=True)

        # All symmetric checks failed
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # 3. Unsupported Algorithm
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=f"Unsupported token signing algorithm: {alg}",
        headers={"WWW-Authenticate": "Bearer"},
    )


# FastAPI Dependencies

async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> TokenData:
    """Extract and validate JWT from Authorization header and resolve canonical organization context."""
    user = await decode_token_async(credentials.credentials)
    if not user.organization_id and user.user_id:
        from api.deps.auth import _resolve_org_context
        db_org_id, db_role = await _resolve_org_context(user.user_id, user.email)
        if db_org_id:
            user.organization_id = db_org_id
            user.tenant_id = db_org_id
        if db_role and user.role == "org_user":
            user.role = db_role
    return user


async def require_admin(current_user: TokenData = Depends(get_current_user)) -> TokenData:
    """Require platform_admin or super_admin role."""
    if current_user.role not in ("platform_admin", "super_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Platform Admin access required",
        )
    return current_user



async def require_any_auth(current_user: TokenData = Depends(get_current_user)) -> TokenData:
    """Any authenticated user."""
    return current_user


def get_tenant_filter(current_user: TokenData) -> Optional[str]:
    """
    Returns tenant_id filter:
    - super_admin / platform_admin: None (can see everything across all organizations)
    - tenant_user: their tenant_id (scoped)
    """
    if current_user.role in ("super_admin", "platform_admin"):
        return None
    return current_user.tenant_id


def assert_tenant_access(current_user: TokenData, tenant_id: str) -> None:
    """Raise 403 if a tenant_user tries to access another tenant's data."""
    if current_user.role in ("platform_admin", "super_admin"):
        return
    clean_tid = str(tenant_id).strip() if tenant_id is not None else ""
    if not clean_tid or clean_tid.lower() in ("null", "undefined"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing or invalid tenant identifier",
        )
    user_org = current_user.organization_id or current_user.tenant_id
    if clean_tid.lower() == "me":
        if not user_org:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="No organization associated with authenticated user",
            )
        return
    # Allow if tenant_id matches the user's organization_id, tenant_id, or user_id
    allowed_ids = {str(i) for i in (user_org, current_user.user_id, current_user.tenant_id) if i}
    if not allowed_ids or clean_tid not in allowed_ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this tenant's data",
        )


# In-memory user store (replace with DB queries in production)
# Used alongside the DB — auth checks use this for fast lookups

# This is populated by the API startup and updated on user creation
_user_cache: dict[str, dict] = {}


def cache_user(user_dict: dict) -> None:
    _user_cache[user_dict["email"]] = user_dict


def get_cached_user(email: str) -> Optional[dict]:
    return _user_cache.get(email)


def build_token_for_user(user: dict) -> str:
    return create_access_token({
        "sub": str(user["id"]),
        "email": user["email"],
        "role": user["role"],
        "tenant_id": str(user["tenant_id"]) if user.get("tenant_id") else None,
    })