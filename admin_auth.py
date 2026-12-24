"""admin_auth.py — Role-based authentication for admin routes."""

import bcrypt
import hmac
from functools import wraps
from flask import request, Response, g

from db import get_db, rate_limit_check, log_admin_action

# Role hierarchy: higher number = more access
ROLE_HIERARCHY = {
    "viewer": 0,
    "moderator": 1,
    "admin": 2,
}

_DUMMY_HASH = None


def _dummy_hash() -> str:
    """A valid bcrypt hash for a throwaway password.

    When a username does not exist we still run a bcrypt comparison so the
    response time matches a real password check (username oracle hardening).
    """
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("timing-equalizer-dummy-password")
    return _DUMMY_HASH


def hash_password(password: str) -> str:
    """Hash a password with bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a password against a bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


def get_current_admin():
    """Look up the current admin user from the request's Basic Auth credentials.

    Returns a dict with id, username, role, is_active — or None if invalid.
    """
    auth = request.authorization
    if not auth or not auth.username or not auth.password:
        return None

    conn = get_db()
    row = conn.execute(
        "SELECT id, username, password_hash, role, is_active FROM admin_users WHERE username = ?",
        (auth.username,),
    ).fetchone()
    conn.close()

    if not row:
        # Equalize timing with a dummy bcrypt check so a missing username is
        # indistinguishable from a wrong password.
        verify_password(auth.password, _dummy_hash())
        return None

    if not row["is_active"]:
        verify_password(auth.password, _dummy_hash())
        return None

    if not verify_password(auth.password, row["password_hash"]):
        return None

    return {
        "id": row["id"],
        "username": row["username"],
        "role": row["role"],
        "is_active": row["is_active"],
    }


def has_role(admin_role: str, required_role: str) -> bool:
    """Check if admin_role meets or exceeds required_role in the hierarchy."""
    return ROLE_HIERARCHY.get(admin_role, -1) >= ROLE_HIERARCHY.get(required_role, 999)


def require_role(required_role: str):
    """Decorator for admin routes. Requires at least the specified role.

    Returns 401 for missing/invalid credentials, 403 for insufficient role.
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            # Import here to avoid circular import
            from config import ADMIN_USER, ADMIN_PASS

            admin = get_current_admin()

            if admin:
                # Valid admin user — check role
                if not has_role(admin["role"], required_role):
                    return Response(
                        "<h1>403 — Forbidden</h1><p>Your role does not have permission to access this page.</p>",
                        403,
                        {"WWW-Authenticate": 'Basic realm="Halal Tech Daily Admin"'},
                    )
                g.current_admin = admin
                return f(*args, **kwargs)

            # No valid admin user — check legacy env-var credentials (one-time migration only)
            # This path is ONLY honored while admin_users is empty. Once anyone has been
            # seeded/created, the legacy env-var pair stops granting access; only records in
            # the admin_users table (checked via get_current_admin above) can authenticate.
            auth = request.authorization
            if (
                auth and auth.username and auth.password
                and hmac.compare_digest(auth.username, ADMIN_USER)
                and hmac.compare_digest(auth.password, ADMIN_PASS)
            ):
                conn = get_db()
                admin_count = conn.execute("SELECT COUNT(*) FROM admin_users").fetchone()[0]
                conn.close()
                if admin_count == 0:
                    _maybe_seed_admin(auth.username, auth.password)
                    g.current_admin = {"id": None, "username": auth.username, "role": "admin", "is_active": 1}
                    return f(*args, **kwargs)

            auth_username = auth.username if auth and auth.username else "unknown"
            client_ip = request.remote_addr or "unknown"
            blocked = (
                rate_limit_check(f"admin-login-ip:{client_ip}", 10, 900)
                or rate_limit_check(f"admin-login-user:{auth_username}", 10, 900)
            )
            log_admin_action(
                None, auth_username, "login_failed", "auth", None,
                {"ip": client_ip, "path": request.path, "rate_limited": bool(blocked)},
            )
            if blocked:
                return Response(
                    "<h1>429 — Too Many Requests</h1><p>Try again later.</p>",
                    429,
                    {"Retry-After": "900"},
                )

            # Nothing valid — return 401
            return Response(
                "<h1>401 — Unauthorized</h1>",
                401,
                {"WWW-Authenticate": 'Basic realm="Halal Tech Daily Admin"'},
            )

        return decorated_function
    return decorator


def _maybe_seed_admin(username: str, password: str):
    """If admin_users table is empty, create an Admin user from the provided credentials."""
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) as cnt FROM admin_users").fetchone()["cnt"]
    if count == 0:
        pw_hash = hash_password(password)
        conn.execute(
            "INSERT INTO admin_users (username, password_hash, role, created_at, is_active) VALUES (?, ?, 'admin', strftime('%s','now'), 1)",
            (username, pw_hash),
        )
        conn.commit()
    conn.close()
