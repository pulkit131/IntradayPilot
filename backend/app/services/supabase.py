import logging
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException

from app.auth import AuthenticatedUser
from app.config import get_settings

logger = logging.getLogger(__name__)


async def rest_request(
    method: str,
    resource: str,
    user: AuthenticatedUser,
    *,
    query: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    prefer: str | None = None,
) -> Any:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_anon_key:
        raise HTTPException(status_code=503, detail="Supabase database is not configured.")
    url = f"{settings.supabase_url.rstrip('/')}/rest/v1/{resource}"
    if query:
        url = f"{url}?{urlencode(query)}"
    headers = {
        "apikey": settings.supabase_anon_key,
        "Authorization": f"Bearer {user.access_token}",
        "Accept": "application/json",
    }
    if payload is not None:
        headers["Content-Type"] = "application/json"
    if prefer:
        headers["Prefer"] = prefer
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(method, url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Could not reach the personal data store.") from exc
    if response.is_error:
        try:
            error = response.json()
        except ValueError:
            error = {}
        message = error.get("message") if isinstance(error, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        hint = error.get("hint") if isinstance(error, dict) else None
        parts = [f"Supabase rejected the personal data request (HTTP {response.status_code}"]
        if isinstance(code, str) and code:
            parts[0] += f", code {code}"
        parts[0] += ")."
        if isinstance(message, str) and message:
            parts.append(message[:500])
        if isinstance(hint, str) and hint:
            parts.append(f"Hint: {hint[:500]}")
        detail = " ".join(parts)
        logger.warning(
            "Supabase REST request failed: method=%s resource=%s status=%s code=%s",
            method,
            resource,
            response.status_code,
            code if isinstance(code, str) else "unknown",
        )
        raise HTTPException(status_code=502, detail=detail)
    if not response.content:
        return None
    try:
        return response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Supabase returned an invalid database response.") from exc
