"""
@file backend/app/llm_config/chatgpt_plan.py
@description The owner's ChatGPT plan as a model provider (ADR-092).

OpenAI's "Sign in with ChatGPT" lets a locally run app send Responses API
requests on the signed-in user's ChatGPT plan instead of an API key
(https://developers.openai.com/siwc/token-sharing-open-source). Pydantic AI
implements the protocol (`pydantic_ai.providers.openai_chatgpt`): the OAuth
flow with PKCE and dynamic client registration, the token refresh, and the
narrower request dialect (streamed, `store: false`, no sampling settings).
This module gives it what ÆHub owns:

- **Where the tokens live**: one secret, AEHUB_CHATGPT_PLAN (the issued
  client id, the access, refresh and ID tokens, the granted scopes), in the
  OS keyring or the encrypted vault (app.core.split_secret); never in a
  file. AEHUB_CHATGPT_HOST_ID is this installation's opaque id, made once.
- **The sign-in**: the owner presses "Continue with ChatGPT" on SETTINGS.
  OpenAI sends the browser back to `http://127.0.0.1:<the API's port>/auth/
  callback` (only the port may vary), served by this API. The `state` ties
  the callback to the attempt; it expires after FLOW_SECONDS.
- **The limits**: the plan's five-hour and weekly limits apply, and OpenAI
  documents no way for an app to read what is left. At the owner's choice
  (ADR-120), ÆHub reads them as the Solomon project does: from the usage
  endpoint the Codex CLI uses (`chatgpt.com/backend-api/wham/usage`), with
  the plan's own token and Codex's client headers, at most every
  USAGE_SECONDS. It is undocumented and may change: then the card says the
  windows are not available, as before. A refused request
  (`subscription_sharing_usage_limit_exceeded`) is remembered and shown,
  with the link to ChatGPT's usage page; the run goes on with the next
  model of the role's chain. If OpenAI's answers carry usage headers
  (`x-codex-*`), their last values are shown too.
- **No price**: requests on the plan cost the plan, not tokens; their cost
  is 0 and never estimated (pricing.price_for, `chatgpt:` models).
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from app.core import split_secret

logger = logging.getLogger(__name__)

PROVIDER = "chatgpt"
SECRET = "AEHUB_CHATGPT_PLAN"
HOST_SECRET = "AEHUB_CHATGPT_HOST_ID"
APP_NAME = "ÆHub"
CALLBACK_PATH = "/auth/callback"
USAGE_PAGE = "https://chatgpt.com/settings/usage"
OPENID_CONFIGURATION = "https://auth.openai.com/.well-known/openid-configuration"
# Waiting for the owner on OpenAI's sign-in page.
FLOW_SECONDS = 600
TIMEOUT_SECONDS = 10.0
MODELS_CACHE_SECONDS = 600

LIMIT_CODES = {
    "subscription_sharing_usage_limit_exceeded": "limit",
    "subscription_sharing_user_not_eligible": "not_eligible",
    "subscription_sharing_usage_unavailable": "unavailable",
    "subscription_sharing_invalid_user": "signed_out",
}
# Usage headers some OpenAI routes send (the Codex CLI reads them); kept
# only when present, never required.
USAGE_HEADER_PREFIX = "x-codex-"

# The plan's windows, read as the Codex CLI reads them (ADR-120). The URL
# comes from the environment only, for the tests.
USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
USAGE_URL_SETTING = "AEHUB_CHATGPT_USAGE_URL"
CODEX_ORIGINATOR = "codex_cli_rs"
CODEX_VERSION = "0.163.0"
USAGE_SECONDS = 300.0
USAGE_RETRY_SECONDS = 300.0
USAGE_MAX_BACKOFF = 3600.0
# Refresh the access token this long before it expires.
TOKEN_MARGIN_SECONDS = 60.0


class SignInFailed(Exception):
    """The sign-in did not complete."""


class NotSignedIn(RuntimeError):
    """No ChatGPT plan is connected."""

    def __init__(self) -> None:
        super().__init__("The ChatGPT plan is not connected: SETTINGS → Models → Continue with ChatGPT.")


# WHERE THE TOKENS LIVE


def _document() -> Dict[str, Any]:
    try:
        raw = split_secret.read_secret(SECRET)
        document = json.loads(raw) if raw else {}
    except Exception as exc:  # noqa: BLE001 - unreadable tokens mean signed out, logged without their content
        logger.warning("The ChatGPT plan sign-in cannot be read: %s", type(exc).__name__)
        return {}
    return document if isinstance(document, dict) else {}


def _credentials(document: Dict[str, Any]) -> Any:
    from pydantic_ai.providers.openai_chatgpt import OpenAIChatGPTCredentials

    return OpenAIChatGPTCredentials(
        client_id=str(document["client_id"]),
        access_token=str(document["access_token"]),
        refresh_token=str(document["refresh_token"]),
        id_token=document.get("id_token"),
        scope=str(document.get("scope") or ""),
    )


def _save(credentials: Any) -> None:
    document = {
        "client_id": credentials.client_id,
        "access_token": credentials.access_token,
        "refresh_token": credentials.refresh_token,
        "id_token": credentials.id_token,
        "scope": credentials.scope,
    }
    split_secret.write_secret(SECRET, json.dumps(document, separators=(",", ":"), sort_keys=True))


def signed_in() -> bool:
    document = _document()
    return bool(document.get("client_id") and document.get("refresh_token"))


def host_id() -> str:
    """This installation's opaque id for OpenAI, made on the first sign-in and kept."""
    current = split_secret.read_secret(HOST_SECRET)
    if current and current.startswith("urn:uuid:"):
        return current
    made = uuid.uuid4().urn
    split_secret.write_secret(HOST_SECRET, made)
    return made


class SecretCredentialSource:
    """Pydantic AI's credential source over the secret: refreshed tokens are kept."""

    async def load(self) -> Any:
        document = _document()
        if not document.get("refresh_token"):
            raise NotSignedIn()
        return _credentials(document)

    async def save(self, credentials: Any) -> None:
        _save(credentials)


# WHO IS SIGNED IN


def _claims(token: Optional[str]) -> Dict[str, Any]:
    """The claims of a JWT, for display only (the sign-in checked the ID token)."""
    import base64

    try:
        payload = str(token or "").split(".")[1]
        decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        claims = json.loads(decoded)
    except Exception:  # noqa: BLE001 - a token that does not decode shows no account
        return {}
    return claims if isinstance(claims, dict) else {}


@dataclass
class LimitNotice:
    """The last time the plan refused a request, and why."""

    kind: str
    code: str
    at: float


@dataclass
class UsageWindow:
    """One usage window OpenAI reported in headers, when it does."""

    name: str
    used_percent: Optional[float] = None
    window_minutes: Optional[int] = None
    resets_in_seconds: Optional[int] = None


@dataclass
class _State:
    limit: Optional[LimitNotice] = None
    windows: Dict[str, UsageWindow] = field(default_factory=dict)
    windows_at: Optional[float] = None
    # The last read of the usage endpoint (ADR-120).
    usage_at: float = 0.0
    usage_retry_at: float = 0.0
    usage_failures: int = 0
    usage_error: Optional[str] = None
    usage_running: bool = False


_state = _State()
_state_lock = threading.Lock()


def status() -> Dict[str, Any]:
    """What SETTINGS shows: connected or not, the account, plan use, the last limit."""
    document = _document()
    connected = bool(document.get("client_id") and document.get("refresh_token"))
    claims = _claims(document.get("id_token")) if connected else {}
    scopes = str(document.get("scope") or "").split()
    with _state_lock:
        limit = asdict(_state.limit) if _state.limit else None
        windows = [asdict(window) for window in _state.windows.values()]
        windows_at = _state.windows_at
    return {
        "connected": connected,
        "email": str(claims.get("email") or "") or None,
        "plan_usage": connected and "chatgpt.tokens.use.direct" in scopes,
        "storage": split_secret.storage_place(),
        "limit": limit,
        "windows": windows,
        "windows_at": windows_at,
        "usage_page": USAGE_PAGE,
    }


# THE PLAN'S WINDOWS, AS CODEX READS THEM (ADR-120)


def account_id(document: Dict[str, Any]) -> Optional[str]:
    """The ChatGPT account the tokens belong to, from the ID token's claims."""
    for token in (document.get("id_token"), document.get("access_token")):
        auth = _claims(token).get("https://api.openai.com/auth")
        if isinstance(auth, dict) and isinstance(auth.get("chatgpt_account_id"), str):
            return str(auth["chatgpt_account_id"])[:200]
    return None


def windows_of(payload: Any) -> Dict[str, UsageWindow]:
    """`rate_limit.primary_window` and `secondary_window` of the usage answer."""
    rate_limit = payload.get("rate_limit") if isinstance(payload, dict) else None
    found: Dict[str, UsageWindow] = {}
    if not isinstance(rate_limit, dict):
        return found
    for name in ("primary", "secondary"):
        window = rate_limit.get(f"{name}_window")
        if not isinstance(window, dict):
            continue
        used = window.get("used_percent")
        if isinstance(used, bool) or not isinstance(used, (int, float)):
            continue
        seconds = window.get("limit_window_seconds")
        resets = window.get("reset_after_seconds")
        if not isinstance(resets, (int, float)) and isinstance(window.get("reset_at"), (int, float)):
            resets = window["reset_at"] - time.time()
        found[name] = UsageWindow(
            name=name,
            used_percent=round(max(0.0, min(100.0, float(used))), 1),
            window_minutes=int(seconds // 60) if isinstance(seconds, (int, float)) and seconds > 0 else None,
            resets_in_seconds=max(0, int(resets)) if isinstance(resets, (int, float)) else None,
        )
    return found


def _usage_headers(token: str, account: str) -> Dict[str, str]:
    return {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "ChatGPT-Account-Id": account,
        "Originator": CODEX_ORIGINATOR,
        "Version": CODEX_VERSION,
        "User-Agent": f"{CODEX_ORIGINATOR}/{CODEX_VERSION}",
    }


async def _fresh_document() -> Dict[str, Any]:
    """The tokens, refreshed first through Pydantic AI when the access token is about to expire."""
    document = _document()
    expires = _claims(document.get("access_token")).get("exp")
    if isinstance(expires, (int, float)) and expires - time.time() < TOKEN_MARGIN_SECONDS:
        source = provider()
        # Any request on the plan's API refreshes and keeps the token.
        await source.client.models.list()
        document = _document()
    return document


async def read_usage(refresh: bool = False, transport: Any = None) -> bool:
    """
    Read the plan's five-hour and weekly windows from the usage endpoint the
    Codex CLI uses, at most every USAGE_SECONDS (`refresh` skips that wait,
    never the back-off after failures). Returns whether new windows were
    read. A plan without an account id in its tokens is not asked.
    """
    import os

    import httpx2

    now = time.time()
    with _state_lock:
        if _state.usage_running or now < _state.usage_retry_at:
            return False
        if not refresh and now - _state.usage_at < USAGE_SECONDS:
            return False
        _state.usage_running, _state.usage_at = True, now
    why: Optional[str] = None  # a code for the log and the tests, never shown
    found: Dict[str, UsageWindow] = {}
    try:
        document = await _fresh_document() if signed_in() else {}
        account = account_id(document)
        token = str(document.get("access_token") or "")
        if not token or not account:
            why = "no_account"
        else:
            url = (os.environ.get(USAGE_URL_SETTING) or "").strip() or USAGE_URL
            async with httpx2.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
                answer = await client.get(url, headers=_usage_headers(token, account))
            if answer.status_code != 200:
                why = f"http_{answer.status_code}"
            else:
                found = windows_of(answer.json())
                why = None if found else "no_windows"
    except Exception as exc:  # noqa: BLE001 - an undocumented endpoint: any failure means no windows
        why = type(exc).__name__
    with _state_lock:
        _state.usage_running = False
        _state.usage_error = why
        if why:
            _state.usage_failures += 1
            delay = USAGE_RETRY_SECONDS * 2 ** (_state.usage_failures - 1)
            _state.usage_retry_at = now + min(USAGE_MAX_BACKOFF, delay)
            return False
        _state.usage_failures, _state.usage_retry_at = 0, 0.0
        _state.windows, _state.windows_at = found, time.time()
    return True


def usage_error() -> Optional[str]:
    with _state_lock:
        return _state.usage_error


def reset_usage_for_tests() -> None:
    with _state_lock:
        _state.usage_at = _state.usage_retry_at = 0.0
        _state.usage_failures, _state.usage_error, _state.usage_running = 0, None, False


def note_failure(error: BaseException) -> Optional[str]:
    """
    Remember a plan error (limit reached, not eligible, unavailable) from a
    failed request. Returns its kind, or None when it is not one.
    """
    text = str(error)
    body = getattr(error, "body", None)
    if body is not None:
        text += " " + (json.dumps(body) if not isinstance(body, str) else body)
    for code, kind in LIMIT_CODES.items():
        if code in text:
            with _state_lock:
                _state.limit = LimitNotice(kind=kind, code=code, at=time.time())
            logger.warning("ChatGPT plan: %s (%s).", kind, code)
            return kind
    return None


def _number(value: Optional[str]) -> Optional[float]:
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def note_headers(headers: Any) -> None:
    """Keep the usage windows an answer reports (x-codex-primary-*, x-codex-secondary-*), if any."""
    found: Dict[str, UsageWindow] = {}
    for name in ("primary", "secondary"):
        used = _number(headers.get(f"{USAGE_HEADER_PREFIX}{name}-used-percent"))
        if used is None:
            continue
        minutes = _number(headers.get(f"{USAGE_HEADER_PREFIX}{name}-window-minutes"))
        resets = _number(headers.get(f"{USAGE_HEADER_PREFIX}{name}-reset-after-seconds"))
        found[name] = UsageWindow(
            name=name,
            used_percent=max(0.0, min(100.0, used)),
            window_minutes=int(minutes) if minutes is not None else None,
            resets_in_seconds=int(resets) if resets is not None else None,
        )
    if found:
        with _state_lock:
            _state.windows = found
            _state.windows_at = time.time()


def note_success() -> None:
    """A request on the plan went through: an old limit notice is no longer true."""
    with _state_lock:
        if _state.limit and _state.limit.kind in ("limit", "unavailable"):
            _state.limit = None


# THE SIGN-IN


@dataclass
class Flow:
    flow: Any
    return_to: str
    owner_id: str
    workspace_id: str
    created: float = field(default_factory=time.monotonic)


_flows: Dict[str, Flow] = {}
_flows_lock = threading.Lock()


def _expire() -> None:
    now = time.monotonic()
    with _flows_lock:
        for state in [state for state, flow in _flows.items() if now - flow.created > FLOW_SECONDS]:
            del _flows[state]


def redirect_uri(port: int) -> str:
    """OpenAI's loopback callback: only the port may vary."""
    return f"http://127.0.0.1:{int(port)}{CALLBACK_PATH}"


def start(port: int, return_to: str, owner_id: str = "", workspace_id: str = "") -> str:
    """
    A new sign-in attempt: the address of OpenAI's page. A second sign-in to
    the same account reuses its registration (client id) and skips choosing
    the account (id_token_hint).
    """
    from pydantic_ai.exceptions import UserError
    from pydantic_ai.providers.openai_chatgpt import OpenAIChatGPTOAuthFlow

    _expire()
    document = _document()
    try:
        flow = OpenAIChatGPTOAuthFlow(
            app_name=APP_NAME,
            host_id=host_id(),
            client_id=document.get("client_id") or None,
            id_token_hint=document.get("id_token") or None,
            redirect_uri=redirect_uri(port),
        )
    except UserError:
        # A kept ID token that no longer decodes: start as a new account.
        flow = OpenAIChatGPTOAuthFlow(app_name=APP_NAME, host_id=host_id(), redirect_uri=redirect_uri(port))

    # Asked again for plan use when the last sign-in did not grant it.
    granted = "chatgpt.tokens.use.direct" in str(document.get("scope") or "").split()
    extra = {"prompt": "consent"} if document and not granted else None
    url = flow.authorization_url(extra_params=extra)
    with _flows_lock:
        _flows[flow.state] = Flow(flow=flow, return_to=return_to, owner_id=owner_id, workspace_id=workspace_id)
    return str(url)


def flow_of(state: str) -> Optional[Flow]:
    _expire()
    with _flows_lock:
        return _flows.get(state)


def refuse(state: str) -> Optional[Flow]:
    with _flows_lock:
        return _flows.pop(state, None)


async def finish(state: str, code: str, client_id: Optional[str]) -> Flow:
    """Exchange the callback's code for tokens and keep them."""
    from pydantic_ai.exceptions import UserError

    with _flows_lock:
        attempt = _flows.pop(state, None)
    if attempt is None:
        raise SignInFailed("This sign-in has expired or was already used.")
    try:
        credentials = await attempt.flow.exchange_code(code, client_id=client_id or None)
    except UserError as exc:
        raise SignInFailed(str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - OpenAI's refusal, told without the tokens
        raise SignInFailed(f"OpenAI did not complete the sign-in ({type(exc).__name__}).") from exc
    _save(credentials)
    clear_models()
    with _state_lock:
        _state.limit = None
    return attempt


async def sign_out() -> bool:
    """
    Revoke the refresh token at OpenAI (best effort) and forget the tokens.
    Returns whether OpenAI confirmed; if not, the owner can still disconnect
    ÆHub in ChatGPT's settings. The registration and the host id stay.
    """
    import httpx

    document = _document()
    revoked = False
    if document.get("refresh_token") and document.get("client_id"):
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
                configuration = (await client.get(OPENID_CONFIGURATION)).json()
                endpoint = str(configuration.get("revocation_endpoint") or "")
                if endpoint.startswith("https://auth.openai.com/"):
                    answer = await client.post(
                        endpoint,
                        data={
                            "token": document["refresh_token"],
                            "token_type_hint": "refresh_token",
                            "client_id": document["client_id"],
                        },
                    )
                    revoked = answer.status_code == 200
        except Exception as exc:  # noqa: BLE001 - signed out here all the same
            logger.warning("The ChatGPT plan's token was not revoked: %s", type(exc).__name__)
    # The client id stays, so the next sign-in to this account reuses it.
    kept = {"client_id": document["client_id"]} if document.get("client_id") else None
    split_secret.write_secret(SECRET, json.dumps(kept) if kept else None)
    clear_models()
    with _state_lock:
        _state.limit = None
        _state.windows = {}
        _state.windows_at = None
        _state.usage_at = _state.usage_retry_at = 0.0
        _state.usage_failures, _state.usage_error = 0, None
    return revoked


# THE PROVIDER AND ITS MODELS


def provider(transport: Any = None) -> Any:
    """
    A Pydantic AI provider on the plan: it refreshes the access token when
    it is about to expire and keeps the new one. One per adapter, since it
    binds its refresh lock to one event loop.
    """
    import httpx2
    from pydantic_ai.providers.openai_chatgpt import OpenAIChatGPTProvider

    if not signed_in():
        raise NotSignedIn()

    async def keep_usage(response: Any) -> None:
        note_headers(response.headers)

    # `transport` is for the tests: an answer without the network.
    client = httpx2.AsyncClient(
        timeout=httpx2.Timeout(600.0, connect=TIMEOUT_SECONDS),
        event_hooks={"response": [keep_usage]},
        transport=transport,
    )
    return OpenAIChatGPTProvider(credential_source=SecretCredentialSource(), http_client=client)


_models: Optional[tuple[float, List[Dict[str, Any]]]] = None
_models_lock = threading.Lock()


def clear_models() -> None:
    global _models
    with _models_lock:
        _models = None


async def models() -> List[Dict[str, Any]]:
    """The models the signed-in plan lists (`visibility: list`), for the role editor."""
    global _models
    with _models_lock:
        if _models and time.monotonic() - _models[0] < MODELS_CACHE_SECONDS:
            return _models[1]

    source = provider()
    raw = await source.client.models.with_raw_response.list()
    payload = json.loads(raw.http_response.text or "{}")
    items = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        items = payload.get("data") if isinstance(payload, dict) else []
    found: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        slug = str(item.get("slug") or item.get("id") or "")
        if not slug or item.get("visibility", "list") != "list":
            continue
        found.append(
            {"id": slug[:200], "name": str(item.get("display_name") or slug)[:200], "context": None, "price": None}
        )
    found.sort(key=lambda model: model["id"])
    with _models_lock:
        _models = (time.monotonic(), found)
    return found


__all__ = [
    "CALLBACK_PATH",
    "FLOW_SECONDS",
    "HOST_SECRET",
    "NotSignedIn",
    "PROVIDER",
    "SECRET",
    "SecretCredentialSource",
    "SignInFailed",
    "USAGE_PAGE",
    "finish",
    "flow_of",
    "host_id",
    "models",
    "note_failure",
    "note_headers",
    "note_success",
    "provider",
    "read_usage",
    "reset_usage_for_tests",
    "usage_error",
    "windows_of",
    "redirect_uri",
    "refuse",
    "sign_out",
    "signed_in",
    "start",
    "status",
]
