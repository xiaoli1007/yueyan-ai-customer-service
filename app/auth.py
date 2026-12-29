"""轻量鉴权：服务端可吊销会话 + PBKDF2 密码哈希 + CSRF（仅标准库）。

角色：admin（老板/店长）与 agent（坐席）。
AUTH_ENABLED=1 时必须显式配置：
- AUTH_SECRET（>=32 字符，非占位值）
- ADMIN_PASSWORD_HASH（以及可选 AGENT_PASSWORD_HASH），由 `python -m app.auth hash-password` 生成
本地演示可设 AUTH_ENABLED=0；旧明文密码仅在显式 ALLOW_PLAINTEXT_PASSWORDS=1 时兼容。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import sys
import time

from . import config, db

PBKDF2_ITERATIONS = 260_000
_HASH_PREFIX = "pbkdf2_sha256$"


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _sign(payload_b64: str) -> str:
    return hmac.new(config.AUTH_SECRET.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()


def hash_password(password: str, salt: bytes | None = None, iterations: int = PBKDF2_ITERATIONS) -> str:
    """生成 pbkdf2_sha256$iterations$salt$hash 格式的密码哈希。"""
    if not password:
        raise ValueError("password must not be empty")
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
    return f"{_HASH_PREFIX}{int(iterations)}${_b64e(salt)}${_b64e(dk)}"


def _is_hash(value: str) -> bool:
    return bool(value) and value.startswith(_HASH_PREFIX) and value.count("$") == 3


def verify_password(password: str, stored: str) -> bool:
    """校验明文密码与存储哈希；默认拒绝明文存储。"""
    if not password or not stored:
        return False
    if _is_hash(stored):
        try:
            _, iterations, salt_b64, hash_b64 = stored.split("$", 3)
            dk = hashlib.pbkdf2_hmac(
                "sha256", password.encode("utf-8"), _b64d(salt_b64), int(iterations)
            )
            return hmac.compare_digest(dk, _b64d(hash_b64))
        except (ValueError, TypeError):
            return False
    if config.ALLOW_PLAINTEXT_PASSWORDS:
        return hmac.compare_digest(password, stored)
    return False


def _credentials() -> dict[str, tuple[str, str]]:
    """返回 {角色: (用户名, 密码哈希或兼容明文)}；未知/无效条目不计入。"""
    out: dict[str, tuple[str, str]] = {}
    if _is_hash(config.ADMIN_PASSWORD_HASH):
        out["admin"] = (config.ADMIN_USERNAME, config.ADMIN_PASSWORD_HASH)
    elif config.ADMIN_PASSWORD and config.ALLOW_PLAINTEXT_PASSWORDS:
        out["admin"] = (config.ADMIN_USERNAME, config.ADMIN_PASSWORD)
    if _is_hash(config.AGENT_PASSWORD_HASH):
        out["agent"] = (config.AGENT_USERNAME, config.AGENT_PASSWORD_HASH)
    elif config.AGENT_PASSWORD and config.ALLOW_PLAINTEXT_PASSWORDS:
        out["agent"] = (config.AGENT_USERNAME, config.AGENT_PASSWORD)
    return out


def login(username: str, password: str) -> str | None:
    """校验用户名/密码；成功返回角色，失败返回 None。每个账号都执行一次 PBKDF2。"""
    username = (username or "").strip()
    password = password or ""
    for role, (u, stored) in _credentials().items():
        u_ok = hmac.compare_digest(username, u)
        p_ok = verify_password(password, stored)
        if u_ok and p_ok:
            return role
    return None


def verify_user_password(role: str, username: str, password: str) -> bool:
    """二次确认当前账号密码（导出/删除等敏感操作使用）。"""
    cred = _credentials().get(role)
    if not cred:
        return False
    u, stored = cred
    return hmac.compare_digest((username or ""), u) and verify_password(password or "", stored)


def credential_fingerprint(role: str, username: str) -> str:
    cred = _credentials().get(role)
    if not cred or cred[0] != username:
        return ""
    return hashlib.sha256(cred[1].encode("utf-8")).hexdigest()[:32]


def _connect():
    db.ensure_db()
    return db.connect()


def _prune_sessions(conn, now: int) -> None:
    # 过期逾 1 天或吊销逾 1 天的记录清理掉；活跃会话不动。
    cutoff = now - 86400
    conn.execute(
        "DELETE FROM sessions WHERE expires_at < ? OR (revoked_at > 0 AND revoked_at < ?)",
        (cutoff, cutoff),
    )


def create_session(role: str, username: str = "") -> tuple[str, str]:
    """创建服务端可吊销会话，返回 (cookie_token, csrf_token)。"""
    username = (username or "")[:80]
    fp = credential_fingerprint(role, username)
    if not fp:
        raise ValueError("账号未配置或已变更，无法创建会话")
    now = int(time.time())
    csrf = secrets.token_urlsafe(24)
    jti = secrets.token_urlsafe(24)
    exp = now + int(config.SESSION_TTL_SECONDS)
    with db.WRITE_LOCK:
        conn = _connect()
        try:
            _prune_sessions(conn, now)
            conn.execute(
                "INSERT INTO sessions(jti, role, username, csrf, credential_fingerprint, created_at, expires_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (jti, role, username, csrf, fp, now, exp),
            )
            conn.commit()
        finally:
            conn.close()
    payload = {"role": role, "username": username, "jti": jti, "exp": exp, "iat": now}
    payload_b64 = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    token = f"{payload_b64}.{_sign(payload_b64)}"
    return token, csrf


def verify_session(token: str | None) -> dict | None:
    """验证签名、服务端会话状态、账号凭据指纹与过期时间；失败返回 None。"""
    if not token or "." not in token or not config.AUTH_SECRET:
        return None
    payload_b64, sig = token.rsplit(".", 1)
    if not payload_b64 or not sig:
        return None
    expected = _sign(payload_b64)
    if not hmac.compare_digest(expected, sig):
        return None
    try:
        payload = json.loads(_b64d(payload_b64).decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(payload, dict):
        return None
    role = payload.get("role")
    username = payload.get("username") or ""
    exp = payload.get("exp")
    jti = payload.get("jti") or ""
    if role not in ("admin", "agent") or not isinstance(exp, (int, float)) or exp < time.time() or not jti:
        return None
    now = int(time.time())
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT role, username, csrf, credential_fingerprint, expires_at, revoked_at "
            "FROM sessions WHERE jti=?", (jti,),
        ).fetchone()
    finally:
        conn.close()
    if not row or int(row["revoked_at"] or 0) > 0 or int(row["expires_at"] or 0) < now:
        return None
    if row["role"] != role or row["username"] != username:
        return None
    if row["credential_fingerprint"] != credential_fingerprint(role, username):
        return None
    out = dict(payload)
    out["csrf"] = row["csrf"]
    return out


def revoke_session(jti: str | None) -> bool:
    if not jti:
        return False
    now = int(time.time())
    with db.WRITE_LOCK:
        conn = _connect()
        try:
            cur = conn.execute(
                "UPDATE sessions SET revoked_at=? WHERE jti=? AND revoked_at=0", (now, jti)
            )
            conn.commit()
            return bool(cur.rowcount)
        finally:
            conn.close()


def parse_cookie(header: str | None) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for part in (header or "").split(";"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k = k.strip()
        if k:
            cookies[k] = v.strip()
    return cookies


def verify_csrf(session_payload: dict | None, provided: str | None) -> bool:
    expected = (session_payload or {}).get("csrf") or ""
    return bool(expected) and bool(provided) and hmac.compare_digest(expected, str(provided))


def validate_security_config() -> None:
    """AUTH_ENABLED=1 时启动前强制检查；弱配置直接拒绝启动。"""
    if not config.AUTH_ENABLED:
        return
    secret = config.AUTH_SECRET or ""
    lowered = secret.lower()
    if len(secret) < 32 or "replace-with" in lowered or "change-me" in lowered or "changeme" in lowered:
        raise RuntimeError(
            "AUTH_ENABLED=1 但 AUTH_SECRET 缺失、过短或仍是占位值；请设置至少 32 字符的随机值"
        )
    for name, value in (
        ("ADMIN_PASSWORD_HASH", config.ADMIN_PASSWORD_HASH),
        ("AGENT_PASSWORD_HASH", config.AGENT_PASSWORD_HASH),
    ):
        if value and not _is_hash(value):
            raise RuntimeError(f"{name} 不是合法的 pbkdf2_sha256 哈希；请用 python -m app.auth hash-password 生成")
    creds = _credentials()
    if not creds:
        extra = ""
        if (config.ADMIN_PASSWORD or config.AGENT_PASSWORD) and not config.ALLOW_PLAINTEXT_PASSWORDS:
            extra = "；检测到明文密码，但 ALLOW_PLAINTEXT_PASSWORDS 默认关闭"
        raise RuntimeError(
            "AUTH_ENABLED=1 但没有有效登录账号：请配置 ADMIN_PASSWORD_HASH（可选 AGENT_PASSWORD_HASH）" + extra
        )
    if "admin" not in creds:
        raise RuntimeError("AUTH_ENABLED=1 但未配置 ADMIN_PASSWORD_HASH")
    # 避免复制模板后仍使用示例弱口令：哈希本身无法判断强度，但可拒绝常见占位口令哈希。
    placeholder_passwords = (
        "replace-with-a-strong-admin-password",
        "replace-with-a-strong-agent-password",
        "admin",
        "password",
    )
    for role, (username, stored) in creds.items():
        for candidate in placeholder_passwords:
            if verify_password(candidate, stored):
                raise RuntimeError(
                    f"{role} 账号仍使用示例/弱口令（{candidate!r}）；请替换密码哈希后再启用鉴权"
                )


def _main(argv: list[str]) -> int:
    import getpass

    if not argv or argv[0] not in ("hash-password", "hash_password"):
        print("用法：python -m app.auth hash-password")
        return 2
    password = getpass.getpass("新密码（输入不回显）: ")
    if len(password) < 12:
        print("密码至少 12 位。", file=sys.stderr)
        return 2
    confirm = getpass.getpass("再输入一次: ")
    if password != confirm:
        print("两次输入不一致。", file=sys.stderr)
        return 2
    print(hash_password(password))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
