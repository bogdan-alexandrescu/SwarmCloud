"""The live browser, swarm-api's half (docs/design/live-browser.md §3.3, §4.2, §5.1-§5.2, §5.8, §5.10).

Lane LB-L9. Read the design before changing anything here. In short, swarm-api
is the ONE place that decides who may see and drive an agent's browser:

  * `open_session` is §3.3 step 1. The WORKER, proving itself with the attempt
    key under its own purpose (`swarm-live-session/v1`, §5.4.1), asks for a
    TUNNEL ticket. One transaction checks the fence (invariant 5: RUNNING under
    this lease and generation, no cancel) and writes `live_sessions/{id}`; the
    ticket is minted after it, valid 60 seconds, and never stored.
  * `viewer_ticket` is §5.2 step 3: a member of the task's tenant gets a
    one-person, one-session, 30-second VIEWER ticket in a response BODY. The
    console sends it as the first message of the socket; the URL carries only
    the session id (§5.2, "Nothing secret travels in a URL").
  * `take`, `renew`, `return_control` and `open_to_members` are §4.2 and §5.1:
    one controller at a time, preemption by the task's owner only, and every
    change written in ONE transaction together with its `live_audit` entry
    (§5.8) and its task event (request LB-B).
  * `admit` and `recheck` are the socket's checks (§5.2): the identity, the
    tenant and the ticket on connect, and membership again every
    `live_membership_recheck_seconds` while it stays open.

THE TICKET. Lane L7's relay verifies what this module mints, against the same
`swarm-live-key` (held by swarm-api and swarm-live only, created by
`scripts/create-secrets.sh`, never a Terraform secret version). The RELAY'S
format (`swarm_live.rendezvous.mint_ticket`) is the one used, restated here,
and a test holds the two together:

    <b64url(payload)>.<b64url(HMAC-SHA256(key, "swarm-live-ticket/v1\\0" + b64url(payload)))>

`payload` is canonical JSON (sorted keys, no spaces) of exactly `session_id`,
`tenant_id`, `task_id`, `attempt_id`, `generation`, `role`, `exp` (unix
seconds, at most 60 s ahead), `nonce` (random, the one-use id the relay
remembers) and `email` (the person's; empty for the gate's tunnel). The key is
the UTF-8 bytes of the secret's value. Base64url is unpadded. The relay
refuses a ticket used twice, expired, or naming another session, tenant or
generation (§5.11), and it trusts NOTHING but the ticket: it has no Firestore
access (owner decision 2026-10-11 (a)).

Roles `tunnel` and `viewer` open a connection. `control` and `release` are
MESSAGES swarm-api sends on a viewer connection it already holds open, when
this person takes or loses control (§4.2): the relay grants the gate's input
to a viewer only on a ticket.

THE DEVICE (LB-DEV-B, §6.1, Q13). The person in control chooses a preset by
NAME, an orientation and touch (`set_device`); never a size (invariant 10).
swarm-api checks that they hold control, audits the choice, and POSTs it to
the relay's `/internal/device` (`mint_device`: the ticket's shape under its
own domain, naming the session as a ticket does), which hands it to the gate.
The gate applies it and REPORTS the device it applied, so `session.device`
changes when the gate says so, never when the request is sent.

ENDING CONTROL AT THE GATE (CONTROL-LAPSE; part of archived issue 1030). Every end of a
person's control -- a lapsed renewal, idle, an expired hold, a preemption, a
lapsed membership, a Return press -- is written here, and after the
transaction commits swarm-api POSTs a revoke to the relay's
`/internal/control` (`mint_control`: the ticket's shape under its own domain,
naming the session, the person, `action` and `cause`), which the relay passes
to the gate as `CONTROL` with nobody in control. Each renewal is posted the
same way, which renews the gate's own control lease: a gate that hears no
renewal takes control back by itself. MEASURED 2026-10-13 (task e8cb...):
control lapsed at 15:11:12Z and was recorded as returned, but only a
`release` ticket on the person's own viewer link could tell the gate, that
link was gone, and the gate held control until a relay restart at 16:03:47Z
-- 72 refused agent connections in 54 minutes. A cancel and the task's end
close the session, which drops the tunnel, and the gate releases control when
its tunnel closes.

A SESSION OUTLIVES ITS ATTEMPT'S LEASE IN FIRESTORE ONLY UNTIL SOMEONE LOOKS.
The task's end clears `current_lease_id`, so a read of the task's current
session finds none, and an episode still open in it stayed open: MEASURED
2026-10-13 (task c6bf0368...), control taken 11:34:19, the task SUCCEEDED
11:40:50 with the episode open. A read that finds no current session now
settles the task's open sessions by their own ids (`_settle_ended`), which
closes them with `attempt_ended` and ends the episode with its audit; the
viewer socket does the same when the relay link drops under it.

CLOSING. When a session closes, or a stale generation is seen, swarm-api POSTs
a close request to the relay's `/internal/close` (`mint_close`: the same shape
under its own domain, `session_id`, `exp`, `nonce`), and the relay drops every
connection of that session (§5.11, invariant 5).

WHO MAY CONTROL (§5.1, Q1, Q6). The owner is `handoff.control_owner`: the
submitter, or for a service account's task its workflow's or schedule's human
owner. With no human owner any member may control. While the agent is asking
for help (`Task.human_wait` set) the owner may open control to every member of
the tenant; a take the agent did not ask for is the owner's alone (Q6).

Nothing here logs, stores or serves a key, a signature or a ticket's value;
the audit records counts, never content (§5.3.3).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal, Mapping, Protocol, Sequence

from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr

from swarm_common.admission import _snapshot
from swarm_common.models import Task, TaskEvent, new_id, utcnow
from swarm_common.profiles import RUNNER_PROFILES, Backend
from swarm_common.states import EventType, ParkReason, TaskState
from swarm_redaction import redact as redact_text

from .childkey import AttemptTuple, verify_proof
from .children import ChildService, _AttemptFields, _lease_is_live, parse_body
from .codec import event_to_firestore
from .errors import ApiError, NotFound, ValidationFailed
from .judgment import (
    DEFAULT_BACKEND,
    TYPESAFE_BACKEND,
    JudgmentSettings,
    settings_mac,
    unavailable_code,
)
from .provider_keys import task_key_scope
from .validation import BROWSER_TOOL_INPUT_KEY, TYPESAFE_PROVIDER
from .handoff import (
    HUMAN_HANDOFFS_METADATA_KEY,
    HUMAN_HOLD_MAX_SECONDS,
    HUMAN_READY_METADATA_KEY,
    HUMAN_UNWATCHED_SECONDS,
    LIVE_AUDIT,
    READY_FRAME_EVENT,
    control_owner,
    extended_deadline,
    first_time,
    log_funnel,
    ready_writes,
    resolution_writes,
    returned_mark,
)
from .handoff import log as handoff_log
from .objects import ObjectAbsent, ObjectUnreadable
from .store import ATTEMPTS, EVENTS, LEASES, TASKS, Store

log = logging.getLogger(__name__)

#: swarm-api's own collection (§8.4): one document per attempt that opened a
#: live path. Not a frozen model, as `admin_roles` is not.
LIVE_SESSIONS = "live_sessions"

#: "Let any member take control" is the TASK's setting, kept on the task
#: document and copied into each new attempt's session when it opens (owner
#: decision 2026-10-13, QA12-11: it reset on a resumed attempt when it lived
#: on the session alone). swarm-api's own fields, written only here; the
#: frozen `Task` model does not read them (`codec.task_from_dict` names the
#: fields it reads), so they cost no contract change.
TASK_OPEN_TO_MEMBERS = "live_open_to_members"
TASK_OPENED_BY = "live_opened_to_members_by"

#: The worker's signing purpose for the tunnel-ticket route (§5.4.1). Lane L4
#: restates it; a hand-off or child signature never verifies as this one.
LIVE_SESSION_PURPOSE = "swarm-live-session/v1"
#: The ticket MAC's domain: the relay's (`swarm_live.rendezvous.TICKET_DOMAIN`).
TICKET_PURPOSE = b"swarm-live-ticket/v1\0"
#: A close request's MAC domain (`swarm_live.rendezvous.CLOSE_DOMAIN`), so a
#: ticket is never a close request and a close request never a ticket.
CLOSE_PURPOSE = b"swarm-live-close/v1\0"
#: A device request's MAC domain (`swarm_live.rendezvous.DEVICE_DOMAIN`):
#: never a ticket and never a close request.
DEVICE_PURPOSE = b"swarm-live-device/v1\0"
#: A control request's MAC domain (`swarm_live.rendezvous.CONTROL_DOMAIN`):
#: never a ticket, a close or a device request.
CONTROL_PURPOSE = b"swarm-live-control/v1\0"
ROLE_TUNNEL = "tunnel"
ROLE_VIEWER = "viewer"
ROLE_CONTROL = "control"
ROLE_RELEASE = "release"
#: The longest life the relay accepts for each role's ticket
#: (`swarm_live.rendezvous.TICKET_TTL_SECONDS`). A setting above it is clamped,
#: since the relay would refuse the ticket anyway (decision (a): exp at most
#: 60 s ahead).
TICKET_MAX_SECONDS = {ROLE_TUNNEL: 60, ROLE_VIEWER: 30, ROLE_CONTROL: 30, ROLE_RELEASE: 30}
#: A close request's life (`swarm_live.rendezvous.CLOSE_TTL_SECONDS`).
CLOSE_SECONDS = 60
#: A device request's life (`swarm_live.rendezvous.DEVICE_TTL_SECONDS`).
DEVICE_SECONDS = 30
#: The relay's device-request field set (`swarm_live.rendezvous._DEVICE_FIELDS`).
DEVICE_FIELDS = frozenset({"session_id", "tenant_id", "task_id", "attempt_id", "generation",
                           "preset", "orientation", "touch", "exp", "nonce"})
#: A control request's life (`swarm_live.rendezvous.CONTROL_TTL_SECONDS`).
CONTROL_SECONDS = 30
#: The relay's control-request field set (`swarm_live.rendezvous._CONTROL_FIELDS`).
CONTROL_FIELDS = frozenset({"session_id", "tenant_id", "task_id", "attempt_id", "generation",
                            "email", "action", "cause", "exp", "nonce"})
CONTROL_REVOKE = "revoke"
CONTROL_RENEW = "renew"
#: The relay's field set; a ticket with any other is refused there.
TICKET_FIELDS = frozenset({"session_id", "tenant_id", "task_id", "attempt_id", "generation",
                           "role", "exp", "nonce", "email"})
#: A ticket is short; anything longer is refused before it is decoded.
MAX_TICKET_CHARS = 2048
#: How long swarm-api waits for the relay to answer a close request.
RELAY_CLOSE_TIMEOUT_SECONDS = 5.0

#: Why control ended without a Return press (§4.2, §5.8). `attempt_ended` is
#: this lane's addition: the attempt stopped holding its lease for a reason
#: that is neither a cancel nor an expired hold (a crash, a reclaim).
END_CAUSES = (
    "idle", "renew_lapsed", "preempted", "membership_lost", "cancelled", "hold_expired",
    "attempt_ended",
)

#: RFB client-to-server message types the audit counts (RFC 6143 §7.5): a key
#: and a pointer event. Counted by their first byte, never read further.
RFB_KEY_EVENT = 4
RFB_POINTER_EVENT = 5

#: How many ended episodes a session remembers for `record_episode_tail`: the
#: last few, so a socket that sees two episodes end inside one poll can still
#: put each one's tail on its own entry.
ENDED_EPISODES_KEPT = 4


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------


class LiveUnavailable(ApiError):
    status_code = 503
    code = "live_unavailable"


class LiveUnauthenticated(ApiError):
    status_code = 403
    code = "live_unauthenticated"


class LiveUnproven(ApiError):
    status_code = 403
    code = "live_unproven"


class LiveFenced(ApiError):
    status_code = 409
    code = "live_fenced"


class LiveNotAvailable(ApiError):
    """The task's profile is not a live-browser profile, or it is not on GKE (§8.1)."""

    status_code = 409
    code = "live_not_available"


class LiveSessionClosed(ApiError):
    status_code = 409
    code = "live_session_closed"


class ControlNotEligible(ApiError):
    status_code = 403
    code = "control_not_eligible"


class ControlHeld(ApiError):
    status_code = 409
    code = "control_held"


class NotController(ApiError):
    status_code = 409
    code = "not_controller"


class TicketRefused(Exception):
    """A ticket that does not verify. Its message never contains the ticket."""


# --------------------------------------------------------------------------
# Tickets
# --------------------------------------------------------------------------


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _ticket_mac(key: str, payload: str, purpose: bytes = TICKET_PURPOSE) -> bytes:
    return hmac.new(key.encode("utf-8"), purpose + payload.encode("ascii"),
                    hashlib.sha256).digest()


def _signed(key: str, body: Mapping[str, Any], purpose: bytes) -> str:
    if not key:
        raise LiveUnavailable("this deployment has no swarm-live-key")
    payload = _b64(json.dumps(dict(body), sort_keys=True, separators=(",", ":")).encode())
    return f"{payload}.{_b64(_ticket_mac(key, payload, purpose))}"


def mint_ticket(key: str, claims: Mapping[str, Any]) -> str:
    """The ticket for `claims`, in the shape the module docstring fixes: a
    fresh `nonce` and an empty `email` are filled in when absent, and any
    field the relay does not know is refused here rather than there."""
    body = {"email": "", **dict(claims)}
    body.setdefault("nonce", secrets.token_hex(16))
    if set(body) != TICKET_FIELDS:
        raise ValueError(f"a live ticket has exactly the fields {sorted(TICKET_FIELDS)}")
    return _signed(key, body, TICKET_PURPOSE)


def mint_close(key: str, session_id: str, *, now: float) -> str:
    """A request to the relay to drop every connection of `session_id`."""
    return _signed(key, {"session_id": session_id, "exp": int(now) + CLOSE_SECONDS,
                         "nonce": secrets.token_hex(16)}, CLOSE_PURPOSE)


def mint_device(key: str, claims: Mapping[str, Any], *, now: float) -> str:
    """A request to the relay to hand the session's gate a device choice:
    the session's five names and `preset`, `orientation`, `touch`."""
    body = {**dict(claims), "exp": int(now) + DEVICE_SECONDS, "nonce": secrets.token_hex(16)}
    if set(body) != DEVICE_FIELDS:
        raise ValueError(f"a device request has exactly the fields {sorted(DEVICE_FIELDS)}")
    return _signed(key, body, DEVICE_PURPOSE)


def mint_control(key: str, claims: Mapping[str, Any], *, now: float) -> str:
    """A request to the relay to tell the session's gate that a person's
    control ended (`revoke`, with its cause) or goes on (`renew`, no cause):
    the session's five names, `email`, `action` and `cause`."""
    body = {**dict(claims), "exp": int(now) + CONTROL_SECONDS, "nonce": secrets.token_hex(16)}
    if set(body) != CONTROL_FIELDS:
        raise ValueError(f"a control request has exactly the fields {sorted(CONTROL_FIELDS)}")
    if body["action"] not in (CONTROL_REVOKE, CONTROL_RENEW):
        raise ValueError("a control request revokes or renews")
    return _signed(key, body, CONTROL_PURPOSE)


def ticket_seconds(role: str, configured: Any) -> int:
    """`configured`, never longer than the relay accepts for `role`."""
    return max(1, min(int(configured), TICKET_MAX_SECONDS[role]))


def verify_ticket(keys: Sequence[str], ticket: Any, *, now: float) -> dict[str, Any]:
    """The claims of `ticket` when any of `keys` made it and it has not expired."""
    if not isinstance(ticket, str) or not ticket or len(ticket) > MAX_TICKET_CHARS:
        raise TicketRefused("no ticket")
    parts = ticket.split(".")
    if len(parts) != 2:
        raise TicketRefused("not a live ticket")
    payload, mac = parts
    try:
        presented = _unb64(mac)
    except (binascii.Error, ValueError):
        raise TicketRefused("malformed") from None
    if not any(
        key and hmac.compare_digest(_ticket_mac(key, payload), presented) for key in keys
    ):
        raise TicketRefused("the ticket did not verify")
    try:
        claims = json.loads(_unb64(payload))
    except (binascii.Error, ValueError):
        raise TicketRefused("malformed") from None
    if not isinstance(claims, dict) or set(claims) != TICKET_FIELDS:
        raise TicketRefused("malformed")
    exp = claims.get("exp")
    if not isinstance(exp, int) or isinstance(exp, bool) or exp <= now:
        raise TicketRefused("expired")
    if claims.get("role") not in (ROLE_TUNNEL, ROLE_VIEWER):
        raise TicketRefused("unknown role")
    return claims


def live_session_message(method: str, path: str, body: bytes, timestamp: str) -> bytes:
    """What the worker signs to ask for a tunnel ticket: the child path's shape
    under its own purpose, so neither signature verifies as the other."""
    digest = hashlib.sha256(body).hexdigest()
    return f"{LIVE_SESSION_PURPOSE}\n{method.upper()}\n{path}\n{digest}\n{timestamp}".encode()


def socket_path(session_id: str) -> str:
    """Where the console opens a session's websocket (decision (b)): through
    IAP to swarm-api, which proxies it to the relay. The session id is not
    secret; the ticket is the first message, never part of this."""
    return f"/v1/live/{session_id}/stream"


def session_id_for(attempt_id: str) -> str:
    """One session per attempt, so a re-ticket after a dropped tunnel finds it."""
    return f"live_{attempt_id}"


# --------------------------------------------------------------------------
# The relay's close route (owner decision 2026-10-11 (a))
# --------------------------------------------------------------------------


class RelayCloser(Protocol):
    def close_session(self, session_id: str) -> None: ...


class RelayDevice(Protocol):
    """The relay's `/internal/device`. `HttpRelayCloser` is the real one;
    a closer without `send_device` (a test's) means no device route."""

    def send_device(self, request: str) -> bool: ...


class RelayControl(Protocol):
    """The relay's `/internal/control`. `HttpRelayCloser` is the real one;
    a closer without `send_control` (a test's) means no control route."""

    def send_control(self, request: str) -> bool: ...


def relay_http_url(ws_url: str, path: str) -> str:
    """`SWARM_LIVE_URL` (`ws://<internal address>:8080`) as the http URL of
    one of the relay's routes on the same port."""
    base = ws_url.strip().rstrip("/")
    if base.startswith("ws://"):
        base = "http://" + base[len("ws://"):]
    elif base.startswith("wss://"):
        base = "https://" + base[len("wss://"):]
    return base + path


class HttpRelayCloser:
    """POSTs a close request to the relay's `/internal/close`, plain HTTP on the
    internal load balancer as the viewer sockets are (decision (b)).

    Never raises. A close the relay did not receive is logged; the relay still
    refuses every ticket for the session once swarm-api stops minting them,
    and the tunnel ends with the stale worker's pod. What is logged is the
    session id and the status, never the request (it is MAC'd).
    """

    def __init__(self, url: str, key: str, *, clock: Callable[[], float] = time.time,
                 timeout: float = RELAY_CLOSE_TIMEOUT_SECONDS) -> None:
        self._url = relay_http_url(url, "/internal/close")
        self._device_url = relay_http_url(url, "/internal/device")
        self._control_url = relay_http_url(url, "/internal/control")
        self._key = key
        self._clock = clock
        self._timeout = timeout

    def close_session(self, session_id: str) -> None:
        import urllib.error
        import urllib.request

        body = mint_close(self._key, session_id, now=self._clock()).encode("ascii")
        request = urllib.request.Request(self._url, data=body, method="POST",
                                         headers={"Content-Type": "text/plain"})
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310 - our own internal URL
                status = response.status
        except urllib.error.HTTPError as exc:
            status = exc.code
        except (OSError, ValueError) as exc:
            log.warning("live relay close for session=%s did not reach the relay (%s)",
                        session_id, type(exc).__name__)
            return
        if status != 200:
            log.warning("live relay refused the close for session=%s (HTTP %s)", session_id, status)

    def _post(self, url: str, request: str, what: str) -> bool:
        """POST a MAC'd request; True on the relay's 200. Never raises; the
        status is logged, never the request."""
        import urllib.error
        import urllib.request

        req = urllib.request.Request(url, data=request.encode("ascii"), method="POST",
                                     headers={"Content-Type": "text/plain"})
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as response:  # noqa: S310 - our own internal URL
                status = response.status
        except urllib.error.HTTPError as exc:
            status = exc.code
        except (OSError, ValueError) as exc:
            log.warning("live relay %s request did not reach the relay (%s)", what, type(exc).__name__)
            return False
        if status != 200:
            log.info("live relay refused a %s request (HTTP %s)", what, status)
        return status == 200

    def send_device(self, request: str) -> bool:
        """POST a device request (`mint_device`) to `/internal/device`. True
        when the relay sent it to the gate; False when it refused it (no
        tunnel there, or the request did not verify) or could not be reached."""
        return self._post(self._device_url, request, "device")

    def send_control(self, request: str) -> bool:
        """POST a control request (`mint_control`) to `/internal/control`.
        True when the relay took it; False when it refused it (no tunnel
        there: the gate's lease and its tunnel's end cover that) or could not
        be reached (the gate's lease covers that too)."""
        return self._post(self._control_url, request, "control")


def relay_closer_for(settings: Any) -> RelayCloser | None:
    """The deployment's closer: none without a relay address or a key."""
    url = getattr(settings, "live_relay_url", "") or ""
    key = getattr(settings, "live_key", "") or ""
    return HttpRelayCloser(url, key) if url and key else None


# --------------------------------------------------------------------------
# Membership
# --------------------------------------------------------------------------


def fresh_membership(authenticator: Any, email: str, tenant: Any) -> bool:
    """Whether `email` belongs to `tenant` NOW, past any cached answer (§5.2:
    "a taking of control always runs a fresh check").

    `Authenticator.is_tenant_member` asks per registered group, as every
    request's tenant resolution does, but through the resolver's 120-second
    cache. The cache entry for this one (person, group) is dropped first: by
    the resolver's own `forget` when it has one, or, for `CloudIdentityGroups`,
    from its membership cache under its lock. A personal tenant is its own
    address and needs no directory.
    """
    principal = (getattr(tenant, "principal", "") or "").strip().lower()
    who = (email or "").strip().lower()
    groups = getattr(authenticator, "_groups", None)
    if principal and getattr(tenant, "kind", "") == "group" and groups is not None:
        forget = getattr(groups, "forget", None)
        if callable(forget):
            forget(who, principal)
        else:
            cache = getattr(groups, "_memberships", None)
            lock = getattr(groups, "_lock", None)
            if isinstance(cache, dict) and lock is not None:
                with lock:
                    cache.pop((who, principal), None)
    return bool(authenticator.is_tenant_member(who, tenant))


# --------------------------------------------------------------------------
# Bodies
# --------------------------------------------------------------------------


class LiveSessionOpen(_AttemptFields):
    task_id: str = Field(min_length=1, max_length=128)


#: The longest domain a take's `confirmed_mismatch` may name (RFC 1035: 253).
MAX_DOMAIN_CHARS = 253


class ConfirmedMismatch(BaseModel):
    """§5.7 item 2: the person was asked twice because the top frame's
    registrable domain was not the one the hand-off expected, and confirmed
    past it. Both names go into the `control_taken` audit entry."""

    model_config = ConfigDict(extra="forbid")

    expected: str = Field(min_length=1, max_length=MAX_DOMAIN_CHARS)
    actual: str = Field(min_length=1, max_length=MAX_DOMAIN_CHARS)


#: The longest preset name accepted before it is looked up (the relay's
#: `MAX_PRESET_CHARS`).
MAX_PRESET_CHARS = 32


class SetDevice(BaseModel):
    """The body of `POST /v1/tasks/{task_id}/live/device`, as the console
    sends it (`setLiveDevice` in apps/swarm-ui/src/api.ts): a preset by NAME
    from `presets`, an orientation (the preset's natural one when absent) and
    the person's touch toggle (left as it is when absent). A width, a scale or
    a user agent is an unknown key, refused (invariant 10)."""

    model_config = ConfigDict(extra="forbid")

    preset: StrictStr = Field(min_length=1, max_length=MAX_PRESET_CHARS)
    orientation: Literal["portrait", "landscape"] | None = None
    touch: StrictBool | None = None


class TakeControl(BaseModel):
    """The body of `POST /v1/tasks/{task_id}/live/control`, as the console
    sends it (`takeLiveControl` in apps/swarm-ui/src/api.ts)."""

    model_config = ConfigDict(extra="forbid")

    preempt: bool = False
    confirmed_mismatch: ConfirmedMismatch | None = None


# --------------------------------------------------------------------------
# What the console is served (the wire the Browser tab parses)
# --------------------------------------------------------------------------
#
# LANE LB-SEAM (archived issue 1030). Lanes L9 (this module) and L11 (the console) were
# built in parallel against different shapes: this route served
# `{available, session_id, state, close_cause, you: {may_take, ...}}` while
# the console reads `{live_browser, session: {..., you: {can_control, ...}}}`,
# so a working live session drew NO Browser tab. The design names the fields
# and not their JSON, so the console's types (`LiveRead` in
# apps/swarm-ui/src/api.ts) are the wire, and these models are the API's
# statement of it. Every live route's `response_model` is one of them, so a
# key this module forgets or renames fails the route itself, and a shared
# fixture of live-wire JSON is validated by these models in pytest AND parsed
# by the console's own loaders in vitest -- a shape seam that a mere
# path-only check never gave it.


class _Wire(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LiveOrigin(_Wire):
    """The top frame's origin as the GATE read it over CDP (§5.7)."""

    origin: str
    host: str
    display_host: str | None = None
    registrable_domain: str
    scheme: str
    ip_literal: bool | None = None
    cert_error: bool | None = None
    #: The top frame's path, redacted, for the caption under the device
    #: (LB-R6): not part of the origin -- the strip never shows it -- but
    #: read from the same committed URL, so it travels with it. Null when the
    #: gate reported none or it did not hold together (`clean_path`).
    path: str | None = None


class LiveDevice(_Wire):
    """The device the gate has applied (§6.1)."""

    preset: str
    orientation: Literal["portrait", "landscape"]
    touch: bool


class LivePreset(_Wire):
    """One of the gate's fixed device presets (§6.1)."""

    name: str
    width: int
    height: int
    scale: float
    mobile: bool


class LiveController(_Wire):
    """The person in control (§4.2). `renew_by` is when control lapses
    unless renewed; the console does not read it."""

    email: str
    since: str | None
    renew_by: str | None = None


class LiveHumanWait(_Wire):
    """`Task.human_wait` as a viewer sees it (§4.1 step 3): no request id,
    no generation."""

    reason: str | None
    expect: str | None
    requested_at: str | None
    deadline: str | None


class LiveYou(_Wire):
    """What THIS caller may do (§5.1). The server decides; the console draws."""

    email: str
    #: May take control now: the owner, or any member once control is opened
    #: while the agent asks for help (§5.1, Q1, Q6).
    can_control: bool
    #: May take control from someone else who holds it: the owner only.
    can_preempt: bool
    #: May open control to every member: the owner only.
    can_open: bool
    #: May switch the device, rotate it and turn touch on or off: the person
    #: in control, nobody else (§6.1, Q13; LB-DEV-B).
    can_switch_device: bool


class LiveToolUse(_Wire):
    """The tool whose tagged CDP connection sent the last command, and when."""

    name: Literal["playwright", "dev-browser", "jev"]
    at: str


class LiveJev(_Wire):
    """Whether jev is registered on this attempt, why not, and whose
    TypeSafe key it runs on (`user`, `tenant`; null when it is not on).

    `no_route`: the workspace judges with an internal backend and the
    tailnet egress to the decision API is off (JEV-OFF, archived issue 1345). Before the
    runner has reported, a task that chose jev or auto is served the reason
    its workspace's backend cannot run (`judgment.unavailable_code`)."""

    enabled: bool
    reason: Literal["no_key", "not_installed", "not_selected", "no_route"] | None
    key_scope: Literal["user", "tenant"] | None


class LiveEgress(_Wire):
    """The live browser's egress as the gate last reported it. `country` is
    this deployment's exit country while residential, else null;
    `last_error` one of the gate's fixed sentences, never a vendor's."""

    mode: Literal["residential", "direct"]
    country: str | None
    state: Literal["ok", "failing", "off"]
    last_error: str | None


class LiveBrowserTool(_Wire):
    """WHICH BROWSER TOOL, AND THE EGRESS (BSTATUS-API; part of archived issue 1030).

    `tool_selected` is the task's own `input.browser_tool` (contract request
    77; `auto` when it named none), served from submission on.
    `tools_available` is what the runner registered for it on the current
    attempt, empty until the gate has reported it; `tool_last_used` the
    tool whose tagged connection last drove the browser, null until one has;
    `egress` null until the gate's first report. Never invented."""

    tool_selected: Literal["auto", "playwright", "dev-browser", "jev"]
    tools_available: list[Literal["playwright", "dev-browser", "jev"]]
    tool_last_used: LiveToolUse | None
    jev: LiveJev
    egress: LiveEgress | None


class LiveSessionView(_Wire):
    session_id: str
    state: Literal["open", "closed"]
    closed_reason: str | None
    #: As the GATE last reported it (LB-DEV-A, `record_report`): null until
    #: the gate's first report reaches a viewer link, and on a page with no
    #: web origin (about:blank). Never invented.
    origin: LiveOrigin | None
    human_wait: LiveHumanWait | None
    controller: LiveController | None
    open_to_members: bool
    #: The device the gate last reported applied; null until it has.
    device: LiveDevice | None
    presets: list[LivePreset]
    you: LiveYou
    #: WHETHER THE AGENT IS USING THIS BROWSER (LIVE-UNUSED; part of archived issue 1030),
    #: as the gate's CDP proxy last reported it: when the agent's first CDP
    #: connection was accepted (null until it has been), how many it holds
    #: now (null while no gate has reported it: an older gate, or no report
    #: yet -- never read as "none"), and when the gate published its first
    #: frame, which the console times "the agent isn't using this browser
    #: yet" from.
    agent_connected_at: str | None = None
    agent_connections: int | None = None
    first_frame_at: str | None = None


class LiveRead(_Wire):
    """`GET /v1/tasks/{task_id}/live/session`, and the answer of every control
    route. `live_browser` is the task's profile's catalogue property
    (`RunnerProfile.live_browser`, contract request 71), true for a
    live-browser task before, during and after its session; `session` is null
    until the gate's tunnel has opened one for the task's current attempt."""

    live_browser: bool
    session: LiveSessionView | None
    #: The browser tool and the egress (BSTATUS-API): null for a task with
    #: no live browser, served for one before, during and after its session.
    browser: LiveBrowserTool | None = None


class LiveTicketView(_Wire):
    """`POST /v1/tasks/{task_id}/live/ticket` (§5.2 step 3)."""

    ticket: str
    session_id: str
    expires_in: int
    socket_path: str


#: The gate's fixed device list (§6.1), as the console's switcher lists it.
#: A RESTATEMENT of `agent_worker.livegate.presets.PRESETS` -- swarm-api does
#: not import the worker -- held equal to it by a test. It is a catalogue, not a
#: reading: which preset is APPLIED is `device`, as the gate reported it.
LIVE_PRESETS: tuple[dict[str, Any], ...] = (
    {"name": "desktop", "width": 1440, "height": 900, "scale": 1.0, "mobile": False},
    {"name": "iphone-15", "width": 393, "height": 852, "scale": 3.0, "mobile": True},
    {"name": "phone-390", "width": 390, "height": 844, "scale": 3.0, "mobile": True},
    {"name": "phone-380", "width": 380, "height": 800, "scale": 3.0, "mobile": True},
    {"name": "pixel-8", "width": 412, "height": 915, "scale": 2.625, "mobile": True},
    {"name": "iphone-se", "width": 375, "height": 667, "scale": 2.0, "mobile": True},
    {"name": "ipad-7", "width": 810, "height": 1080, "scale": 2.0, "mobile": True},
)


# --------------------------------------------------------------------------
# The gate's report: the top frame's origin and the device (LB-DEV-A)
# --------------------------------------------------------------------------
#
# The gate reads both from Chromium and sends them over its tunnel; the relay
# keeps the latest and sends it, as `{"type": "report", "origin", "device"}`,
# to every viewer link -- which is swarm-api's own proxied socket
# (routes/live.py `_Proxy`). The relay has no Firestore (decision (a)), so
# swarm-api is the one writer of `live_sessions/{id}`, as for everything else
# on it. The origin is UNTRUSTED PAGE DATA that the console shows as the
# anti-phishing strip (§5.7): every field is checked against the others here,
# before it is stored and again when it is served, and anything that does not
# hold together is null -- shown as "not reported", never as a site.
# The origin carries the top frame's PATH beside it (LB-R6), for the caption
# under the device: checked and redacted again by `clean_path`, and null on
# its own when it fails, so a bad path never blanks the strip.

REPORT_TYPE = "report"
#: The relay's limit (`swarm_live.rendezvous.MAX_REPORT_BYTES`); its text is
#: at most this long for anything the gate can send.
MAX_REPORT_CHARS = 4096
_ORIGIN_KEYS = frozenset(LiveOrigin.model_fields)
_ORIGIN_REQUIRED = frozenset({"origin", "host", "registrable_domain", "scheme"})
_DEVICE_KEYS = frozenset(LiveDevice.model_fields)
_SCHEME_PORTS = {"https:": 443, "http:": 80}
_HOSTNAME = re.compile(r"[a-z0-9_]([a-z0-9_-]{0,62})(\.[a-z0-9_]([a-z0-9_-]{0,62}))*")
_PORT = re.compile(r"[1-9][0-9]{0,4}")


def _host_ip(host: str) -> bool | None:
    """True for an IP literal (IPv6 in brackets), False for a host name, None for neither."""
    inner = host[1:-1] if host.startswith("[") and host.endswith("]") else None
    try:
        address = ipaddress.ip_address(inner if inner is not None else host)
    except ValueError:
        return None if inner is not None or not _HOSTNAME.fullmatch(host) else False
    return (inner is not None) == (address.version == 6)


def _printable(text: str) -> bool:
    """No control, format (bidi overrides), private-use or unassigned character."""
    return all(unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") for c in text)


def _encoded(display: str) -> str | None:
    """`display` as its punycode host, or None when it does not encode."""
    try:
        return ".".join(label if label.isascii() else label.encode("idna").decode("ascii")
                        for label in display.split("."))
    except UnicodeError:
        return None


#: The gate's limit (`agent_worker.livegate.report.MAX_PATH_CHARS`).
MAX_PATH_CHARS = 256


def clean_path(raw: Any) -> str | None:
    """`raw` as the caption's path -- `/...`, no query, no fragment, printable,
    at most `MAX_PATH_CHARS`, redacted again -- else None.

    A path that fails is null and never takes its origin with it: the strip
    is the anti-phishing defence (§5.7) and does not depend on the path."""
    if (not isinstance(raw, str) or not raw.startswith("/") or len(raw) > MAX_PATH_CHARS
            or "?" in raw or "#" in raw or not _printable(raw)):
        return None
    return redact_text(raw).text


def clean_origin(raw: Any) -> dict[str, Any] | None:
    """`raw` as a `LiveOrigin` whose fields agree with each other, else None."""
    if not isinstance(raw, dict) or not _ORIGIN_REQUIRED <= set(raw) <= _ORIGIN_KEYS:
        return None
    origin, host, domain, scheme = (raw[k] for k in ("origin", "host", "registrable_domain", "scheme"))
    display, ip_flag, cert = (raw.get(k) for k in ("display_host", "ip_literal", "cert_error"))
    if not all(isinstance(v, str) for v in (origin, host, domain, scheme)):
        return None
    if scheme not in _SCHEME_PORTS or not 0 < len(host) <= MAX_DOMAIN_CHARS + 2:
        return None
    ip = _host_ip(host)
    if ip is None or (ip and len(host) > 41) or (not ip and len(host) > MAX_DOMAIN_CHARS):
        return None
    if not all(v is None or isinstance(v, bool) for v in (ip_flag, cert)) or (ip_flag is not None and ip_flag != ip):
        return None
    base = f"{scheme[:-1]}://{host}"
    port = origin[len(base) + 1:] if origin.startswith(base + ":") else None
    if origin != base and (port is None or not _PORT.fullmatch(port) or int(port) > 65535
                           or int(port) == _SCHEME_PORTS[scheme]):
        return None
    if ip:
        if domain != "":
            return None
    elif not (domain == host or (host.endswith("." + domain) and _HOSTNAME.fullmatch(domain))):
        return None
    if display is not None:
        if (not isinstance(display, str) or not 0 < len(display) <= MAX_DOMAIN_CHARS + 2
                or not _printable(display) or (display if ip else _encoded(display)) != host):
            return None
    return {"origin": origin, "host": host, "display_host": display, "registrable_domain": domain,
            "scheme": scheme, "ip_literal": ip_flag, "cert_error": cert,
            "path": clean_path(raw.get("path"))}


def live_preset(name: Any) -> dict[str, Any] | None:
    """The gate's preset called `name`, or None."""
    return next((p for p in LIVE_PRESETS if p["name"] == name), None)


def clean_device(raw: Any) -> dict[str, Any] | None:
    """`raw` as a `LiveDevice` naming one of the gate's presets, else None.

    A preset by name only (invariant 10): a size, a scale or an unknown name
    is refused, and so is a `touch` the named preset does not have. A touch
    preset may report touch off: that is the person's toggle (LB-DEV-B)."""
    if not isinstance(raw, dict) or set(raw) != _DEVICE_KEYS:
        return None
    preset = live_preset(raw["preset"])
    if (preset is None or raw["orientation"] not in ("portrait", "landscape")
            or not isinstance(raw["touch"], bool) or (raw["touch"] and not preset["mobile"])):
        return None
    return {"preset": preset["name"], "orientation": raw["orientation"], "touch": raw["touch"]}


#: The most agent connections believed: Playwright opens one, a tool a few.
MAX_AGENT_CONNECTIONS = 64


def _epoch(raw: Any) -> datetime | None:
    """Epoch seconds the gate reported, as a UTC datetime, or None. An aware
    datetime -- one `clean_agent` already read -- is itself, so a report is
    checked again unchanged (`record_report`)."""
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not 0 < raw < 1e11:
        return None
    try:
        return datetime.fromtimestamp(float(raw), tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def clean_agent(raw: Any) -> dict[str, Any] | None:
    """The report's `agent` (the gate's report.py `agent_report`, LIVE-UNUSED)
    as `{connected_at, connections, first_frame_at}` -- the times as UTC
    datetimes or None -- or None when it does not hold together."""
    if not isinstance(raw, dict) or set(raw) != {"connected_at", "connections", "first_frame_at"}:
        return None
    count = raw["connections"]
    if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= MAX_AGENT_CONNECTIONS:
        return None
    connected, frame = _epoch(raw["connected_at"]), _epoch(raw["first_frame_at"])
    if (raw["connected_at"] is not None and connected is None) or (raw["first_frame_at"] is not None and frame is None):
        return None
    if count > 0 and connected is None:
        return None  # connected now, but never connected: not a reading
    return {"connected_at": connected, "connections": count, "first_frame_at": frame}


#: The browser tools and the jev reasons (BSTATUS-API). The tools are the
#: catalogue's `browser_tool` choices but `auto` (contract request 77); the
#: reasons are `agent_worker.browser_tools.JEV_REASONS`, restated because this
#: image does not carry the worker, and held equal by the parity script.
BROWSER_TOOL_CHOICES: tuple[str, ...] = tuple(
    RUNNER_PROFILES["claude-code-browser"].inputs["browser_tool"].choices)
BROWSER_TOOLS: tuple[str, ...] = tuple(c for c in BROWSER_TOOL_CHOICES if c != "auto")
JEV_REASONS: tuple[str, ...] = ("no_key", "not_installed", "not_selected", "no_route")
#: The longest egress error kept (the gate's report.MAX_EGRESS_ERROR_CHARS).
MAX_EGRESS_ERROR_CHARS = 200


def _clean_tools(raw: Any) -> dict[str, Any] | None:
    """The runner's registration (`browser_tools.Choice.state()`), or None."""
    if not isinstance(raw, dict) or set(raw) != {"tool_selected", "tools_available", "jev"}:
        return None
    selected, tools, jev = raw["tool_selected"], raw["tools_available"], raw["jev"]
    if selected not in BROWSER_TOOL_CHOICES or not isinstance(tools, list) or not tools \
            or len(tools) > len(BROWSER_TOOLS) or len(set(map(str, tools))) != len(tools) \
            or not all(isinstance(t, str) and t in BROWSER_TOOLS for t in tools) \
            or "playwright" not in tools or (selected == "playwright" and tools != ["playwright"]):
        return None
    if not isinstance(jev, dict) or set(jev) != {"enabled", "reason"} or not isinstance(jev["enabled"], bool):
        return None
    enabled, reason = jev["enabled"], jev["reason"]
    if enabled != ("jev" in tools) or (enabled and reason is not None) \
            or (not enabled and reason not in JEV_REASONS):
        return None
    return {"tool_selected": selected, "tools_available": list(tools),
            "jev": {"enabled": enabled, "reason": reason}}


def _clean_egress(raw: Any) -> dict[str, Any] | None:
    """The gate's `{mode, state, last_error}`, or None. Direct is off and
    carries no error; residential is ok without an error or failing with one,
    printable, at most `MAX_EGRESS_ERROR_CHARS`, and redacted again."""
    if not isinstance(raw, dict) or set(raw) != {"mode", "state", "last_error"}:
        return None
    mode, state, error = raw["mode"], raw["state"], raw["last_error"]
    if mode == "direct":
        return {"mode": mode, "state": "off", "last_error": None} \
            if state == "off" and error is None else None
    if mode != "residential" or state not in ("ok", "failing"):
        return None
    if error is not None and (not isinstance(error, str) or not 0 < len(error) <= MAX_EGRESS_ERROR_CHARS
                              or not _printable(error)):
        return None
    if (state == "ok") != (error is None):
        return None
    return {"mode": mode, "state": state, "last_error": None if error is None else redact_text(error).text}


def clean_browser(raw: Any) -> dict[str, Any] | None:
    """The report's `browser` (the gate's report.py `browser_report`,
    BSTATUS-API) as `{tools, tool_last_used, egress}` -- `tool_last_used.at`
    a UTC datetime -- or None when it does not hold together. Key by key:
    an unknown key anywhere refuses the whole of it."""
    if not isinstance(raw, dict) or set(raw) != {"tools", "tool_last_used", "egress"}:
        return None
    tools = None if raw["tools"] is None else _clean_tools(raw["tools"])
    if raw["tools"] is not None and tools is None:
        return None
    used = raw["tool_last_used"]
    last: dict[str, Any] | None = None
    if used is not None:
        if not isinstance(used, dict) or set(used) != {"name", "at"} or used["name"] not in BROWSER_TOOLS:
            return None
        at = _epoch(used["at"])
        if at is None:
            return None
        last = {"name": used["name"], "at": at}
    egress = _clean_egress(raw["egress"])
    if egress is None:
        return None
    return {"tools": tools, "tool_last_used": last, "egress": egress}


#: Keys a report MAY carry besides `type`, `origin` and `device`.
_REPORT_OPTIONAL = frozenset({"agent", "browser"})


def parse_report(text: Any) -> dict[str, Any] | None:
    """A relay text message as `{"origin", "device"}`, each checked (null when
    it fails), or None when the message is not a well-formed report at all.
    A report that carries `agent` (LIVE-UNUSED) has it too, checked by
    `clean_agent`, and one that carries `browser` (BSTATUS-API) has it,
    checked by `clean_browser`; one that carries neither is read exactly as
    before. Any other key refuses the report."""
    if not isinstance(text, str) or len(text) > MAX_REPORT_CHARS:
        return None
    try:
        message = json.loads(text)
    except ValueError:
        return None
    if not isinstance(message, dict) or set(message) - _REPORT_OPTIONAL != {"type", "origin", "device"} \
            or message["type"] != REPORT_TYPE:
        return None
    report = {"origin": clean_origin(message["origin"]), "device": clean_device(message["device"])}
    if "agent" in message:
        report["agent"] = clean_agent(message["agent"])
    if "browser" in message:
        report["browser"] = clean_browser(message["browser"])
    return report


def profile_is_live(runner_profile: Any) -> bool:
    """`RunnerProfile.live_browser` for this profile name: the catalogue's
    word, never inferred from the name (contract request 71, invariant 10)."""
    profile = RUNNER_PROFILES.get(str(runner_profile or ""))
    return bool(profile is not None and getattr(profile, "live_browser", False))


# --------------------------------------------------------------------------
# One transaction's worth of changes
# --------------------------------------------------------------------------


@dataclass
class _Plan:
    """Everything one transaction writes, flushed once at its end, so a
    control change and its audit entry cannot be separated (§5.8)."""

    db: Any
    task: dict[str, Any]
    session: dict[str, Any] | None
    session_ref: Any
    now: datetime
    session_update: dict[str, Any] = field(default_factory=dict)
    task_update: dict[str, Any] = field(default_factory=dict)
    audits: list[tuple[str, str | None, dict[str, Any], str | None]] = field(default_factory=list)
    events: list[tuple[EventType, dict[str, Any], str | None]] = field(default_factory=list)
    resolve_by: str | None = None
    resolve: bool = False
    #: Each control this transaction ended, as (email, cause): told to the
    #: gate once it commits (`LiveService._tell_gate`).
    ended: list[tuple[str, str]] = field(default_factory=list)
    #: The person whose control this transaction renewed, if any.
    renewed: str | None = None
    #: The hand-off this plan resolved, for `log_funnel` once it committed.
    resolved: list[dict[str, Any]] = field(default_factory=list)

    # -- reads of the planned state ---------------------------------------

    @property
    def state(self) -> dict[str, Any]:
        return {**(self.session or {}), **self.session_update}

    @property
    def controller(self) -> dict[str, Any] | None:
        current = self.state.get("controller")
        return current if isinstance(current, dict) else None

    @property
    def wait(self) -> dict[str, Any] | None:
        wait = self.task_update.get("human_wait", self.task.get("human_wait"))
        return wait if isinstance(wait, dict) else None

    # -- writes -------------------------------------------------------------

    def audit(self, entry: str, email: str | None, detail: dict[str, Any],
              entry_id: str | None = None) -> None:
        self.audits.append((entry, email, detail, entry_id))

    def set_wait_controller(self, value: dict[str, Any] | None, deadline: datetime | None) -> None:
        wait = self.wait
        if wait is None:
            return
        wait = dict(wait)
        wait["controller"] = value
        if deadline is not None:
            wait["deadline"] = deadline
        self.task_update["human_wait"] = wait

    def end_control(self, cause: str, *, keys: int = 0, pointers: int = 0) -> None:
        """Control ends: `control_returned` for the Return press, else
        `control_ended` with its cause. One episode, one entry, with counts."""
        current = self.controller
        if current is None:
            return
        since = current.get("since")
        held = (self.now - since).total_seconds() if isinstance(since, datetime) else None
        detail = {
            "cause": cause,
            "episode_id": current.get("episode_id"),
            "keys": int(current.get("keys") or 0) + keys,
            "pointer_events": int(current.get("pointers") or 0) + pointers,
            "held_seconds": int(held) if held is not None else None,
        }
        # The entries' ids are kept on the session, so input a socket had not
        # flushed when the episode ended is added to them (`record_episode_tail`).
        audit_id, event_id = new_id("la"), new_id("ev")
        ended = self.state.get("ended_episodes")
        ended = [e for e in ended if isinstance(e, dict)] if isinstance(ended, list) else []
        self.session_update["ended_episodes"] = [*ended, {
            "episode_id": current.get("episode_id"),
            "email": current.get("email"),
            "audit_id": audit_id,
            "event_id": event_id,
        }][-ENDED_EPISODES_KEPT:]
        self.session_update["controller"] = None
        self.ended.append((str(current.get("email") or ""), cause))
        if self.renewed == current.get("email"):
            self.renewed = None
        self.audit("control_returned" if cause == "returned" else "control_ended",
                   current.get("email"), detail, audit_id)
        self.events.append((EventType.HUMAN_CONTROL_RETURNED,
                            {**detail, "email": current.get("email")}, event_id))
        self.set_wait_controller(None, None)

    def close(self, cause: str) -> None:
        control_cause = cause if cause in END_CAUSES else "attempt_ended"
        self.end_control(control_cause)
        self.session_update.update(
            {"state": "closed", "closed_at": self.now, "close_cause": cause}
        )
        self.audit("session_closed", None, {"cause": cause})

    def flush(self, txn: Any) -> None:
        session = self.state
        task_ref = self.db.collection(TASKS).document(self.task["id"])
        if self.session_update:
            txn.update(self.session_ref, {**self.session_update, "updated_at": self.now})
        if self.resolve:
            # The rest of the plan's task fields ride the same write (a
            # return's mark, LB-RETURN); the wait is the resolution's.
            resolution_writes(txn, self.db, self.task, outcome="returned", now=self.now,
                              by=self.resolve_by, lease_id=session.get("lease_id"),
                              recorded=self.resolved,
                              extra={k: v for k, v in self.task_update.items()
                                     if k != "human_wait"})
        elif self.task_update:
            txn.update(task_ref, {**self.task_update, "updated_at": self.now})
        for event_type, detail, event_id in self.events:
            event = TaskEvent(
                event_id=event_id or new_id("ev"),
                task_id=self.task["id"],
                tenant_id=self.task["tenant_id"],
                type=event_type,
                at=self.now,
                # The session's attempt on the event's own fields as well as in
                # `detail` (LB-V6): the Attempts tab groups on these.
                attempt_id=session.get("attempt_id"),
                lease_id=session.get("lease_id"),
                generation=session.get("generation"),
                detail={**detail, "session_id": session.get("id"),
                        "attempt_id": session.get("attempt_id"),
                        "generation": session.get("generation")},
            )
            txn.set(task_ref.collection(EVENTS).document(event.event_id),
                    event_to_firestore(event))
        for entry, email, detail, entry_id in self.audits:
            write_audit(txn, self.db, session, entry, email=email, detail=detail, now=self.now,
                        entry_id=entry_id)


def write_audit(
    writer: Any, db: Any, session: Mapping[str, Any], entry: str, *, email: str | None,
    detail: Mapping[str, Any], now: datetime, entry_id: str | None = None,
) -> None:
    """One `live_audit` entry, in the shape `handoff._audit` writes, through
    `writer` (the caller's transaction, or the collection for an entry that
    records no other change: a viewer joining or leaving)."""
    entry_id = entry_id or new_id("la")
    doc = {
        "id": entry_id,
        "entry": entry,
        "task_id": session.get("task_id"),
        "tenant_id": session.get("tenant_id"),
        "session_id": session.get("id"),
        "attempt_id": session.get("attempt_id"),
        "generation": session.get("generation"),
        "email": email,
        "at": now,
        "detail": dict(detail),
    }
    ref = db.collection(LIVE_AUDIT).document(entry_id)
    if writer is None:
        ref.set(doc)
    else:
        writer.set(ref, doc)


# --------------------------------------------------------------------------
# What a person is told
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Admission:
    """A socket that passed §5.2: who, which tenant, which session."""

    email: str
    tenant_id: str
    task_id: str
    session_id: str
    attempt_id: str
    generation: int
    ticket: str


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _ready_at(task: Mapping[str, Any]) -> datetime | None:
    """When a person last pressed "I'm ready" on this task (handoff.human_ready
    stores it in the metadata as ISO text), or None."""
    metadata = task.get("metadata") if isinstance(task.get("metadata"), Mapping) else {}
    ready = metadata.get(HUMAN_READY_METADATA_KEY)
    at = ready.get("at") if isinstance(ready, Mapping) else None
    if not isinstance(at, str):
        return None
    try:
        parsed = datetime.fromisoformat(at)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def _stored_time(value: Any) -> datetime | None:
    """A time `record_report` stored, or None: anything else is not served."""
    return value if isinstance(value, datetime) else None


def _stored_count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_AGENT_CONNECTIONS:
        return None
    return value


class LiveService:
    """The live routes' logic. Built per request from the app context."""

    def __init__(
        self,
        *,
        settings: Any,
        db: Any,
        store: Store,
        authenticator: Any,
        children: ChildService | None = None,
        relay: RelayCloser | None = None,
        now: Callable[[], datetime] = utcnow,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._settings = settings
        self._db = db
        self._store = store
        self._authenticator = authenticator
        self._children = children
        self._relay = relay
        self._now = now
        self._clock = clock

    # -- settings ------------------------------------------------------------

    def _s(self, name: str, default: Any) -> Any:
        return getattr(self._settings, name, default)

    @property
    def _keys(self) -> tuple[str, ...]:
        return tuple(k for k in (self._s("live_key", ""), self._s("live_key_previous", "")) if k)

    def _require_key(self) -> str:
        key = self._s("live_key", "")
        if not key:
            raise LiveUnavailable(
                "this deployment has no swarm-live-key, so it offers no live browser"
            )
        return key

    # -- §3.3 step 1: the worker's tunnel ticket ---------------------------

    def _prove(self, authorization: str | None, attempt: AttemptTuple, *, path: str,
               body: bytes, proof: str | None, timestamp: str | None) -> None:
        """§5.4.1, as the hand-off routes prove the worker. Every failure of
        the signature is the same 403."""
        children = self._children
        if children is None or not children._keys.configured:
            raise LiveUnavailable(
                "this deployment has no swarm-child-key, so no attempt key can be proven"
            )
        try:
            children.authenticate_worker(authorization, attempt.tenant_id)
        except ApiError as exc:
            if exc.status_code == 429:
                raise
            raise LiveUnauthenticated(
                "only this tenant's worker service account may call this route"
            ) from None
        unproven = LiveUnproven("the attempt proof did not verify for this attempt")
        if not proof or not timestamp or not re.fullmatch(r"\d{1,12}", timestamp):
            raise unproven
        skew = int(self._s("child_proof_skew_seconds", 120))
        if abs(self._clock() - int(timestamp)) > skew:
            raise unproven
        registration = children._registration(attempt)
        if registration is None:
            raise unproven
        if not verify_proof(registration["public_key"], proof,
                            live_session_message("POST", path, body, timestamp)):
            raise unproven

    def open_session(
        self, authorization: str | None, attempt_id: str, raw: bytes, *, path: str,
        proof: str | None, timestamp: str | None,
    ) -> tuple[dict[str, Any], bool]:
        key = self._require_key()
        if len(raw) > 4096:
            raise ValidationFailed("a live-session request is at most 4096 bytes")
        body: LiveSessionOpen = parse_body(LiveSessionOpen, raw)
        if body.attempt_id != attempt_id:
            raise ValidationFailed("the body's attempt_id is not the path's")
        attempt = AttemptTuple(body.tenant_id, body.task_id, body.attempt_id, body.lease_id,
                               body.generation)
        self._prove(authorization, attempt, path=path, body=raw, proof=proof,
                    timestamp=timestamp)

        task_ref = self._db.collection(TASKS).document(attempt.task_id)
        lease_ref = self._db.collection(LEASES).document(attempt.lease_id)
        attempt_ref = self._db.collection(ATTEMPTS).document(attempt.attempt_id)
        session_id = session_id_for(attempt.attempt_id)
        session_ref = self._db.collection(LIVE_SESSIONS).document(session_id)
        now = self._now()

        @firestore.transactional
        def _apply(txn: Any) -> bool:
            task_snap = _snapshot(txn.get(task_ref))
            lease_snap = _snapshot(txn.get(lease_ref))
            attempt_snap = _snapshot(txn.get(attempt_ref))
            session_snap = _snapshot(txn.get(session_ref))
            task = task_snap.to_dict() if task_snap.exists else None
            lease = lease_snap.to_dict() if lease_snap.exists else None
            if (
                task is None
                or task.get("state") != TaskState.RUNNING.value
                or task.get("cancel_requested")
                or not _lease_is_live(task, lease, attempt, now)
            ):
                raise LiveFenced(
                    "the task is not RUNNING under this attempt's live lease, or a cancel "
                    "was requested; no live session was opened"
                )
            # §8.1: a live-browser profile, on GKE, in this attempt's record.
            backend = (attempt_snap.to_dict() or {}).get("backend") if attempt_snap.exists else None
            if (
                not profile_is_live(task.get("runner_profile"))
                or backend != Backend.GKE_AUTOPILOT.value
            ):
                raise LiveNotAvailable(
                    "this task's profile is not a live-browser profile running on GKE "
                    "Autopilot, so it has no live browser"
                )
            if session_snap.exists:
                existing = session_snap.to_dict() or {}
                if existing.get("state") != "open":
                    raise LiveSessionClosed(
                        "this attempt's live session was closed; its live path has ended"
                    )
                txn.update(session_ref, {"tunnel_tickets": int(existing.get("tunnel_tickets")
                                                               or 0) + 1, "updated_at": now})
                return False
            carried = bool(task.get(TASK_OPEN_TO_MEMBERS))
            session = {
                "id": session_id,
                "tenant_id": attempt.tenant_id,
                "task_id": attempt.task_id,
                "attempt_id": attempt.attempt_id,
                "lease_id": attempt.lease_id,
                "generation": attempt.generation,
                "state": "open",
                "opened_at": now,
                "updated_at": now,
                "closed_at": None,
                "close_cause": None,
                "controller": None,
                # MEMBER CONTROL BELONGS TO THE TASK (owner decision
                # 2026-10-13, QA12-11): a resumed attempt's session starts as
                # the submitter last left it, not closed again behind them.
                "open_to_members": carried,
                "opened_to_members_by": task.get(TASK_OPENED_BY) if carried else None,
                "tunnel_tickets": 1,
            }
            ready_at = _ready_at(task)
            if ready_at is not None:
                # "I'm ready" -> this attempt's first frame (`record_report`).
                session["human_ready_at"] = ready_at
            txn.set(session_ref, session)
            opened = {"profile": task.get("runner_profile")}
            if carried:
                opened["open_to_members"] = True
            write_audit(txn, self._db, session, "session_opened", email=None,
                        detail=opened, now=now)
            return True

        try:
            created = _apply(self._db.transaction())
        except LiveFenced:
            # A stale generation, seen: its session (if it ever opened one)
            # closes, and the relay drops it (invariant 5, §5.11).
            self._close_stale(attempt.tenant_id, attempt.task_id, session_id)
            raise
        if created:
            # A new attempt's session makes every earlier one of this task
            # stale; nobody may be watching them, so nothing else would close
            # them at the relay.
            self._close_others(attempt.tenant_id, attempt.task_id, session_id)
        seconds = ticket_seconds(ROLE_TUNNEL, self._s("live_tunnel_ticket_seconds", 60))
        exp = int(self._clock()) + seconds
        ticket = mint_ticket(key, {
            "session_id": session_id,
            "tenant_id": attempt.tenant_id,
            "task_id": attempt.task_id,
            "attempt_id": attempt.attempt_id,
            "generation": attempt.generation,
            "role": ROLE_TUNNEL,
            "exp": exp,
        })
        return {"session_id": session_id, "ticket": ticket, "expires_in": seconds}, created

    # -- telling the relay (decision (a)) ----------------------------------

    def close_relay(self, session_id: str) -> None:
        """Ask the relay to drop every connection of `session_id`. Never raises."""
        if self._relay is None:
            return
        try:
            self._relay.close_session(session_id)
        except Exception as exc:  # noqa: BLE001 - a close is best effort; the caller's answer stands
            log.warning("live relay close for session=%s failed (%s)", session_id, type(exc).__name__)

    def _relay_control(self, session: Mapping[str, Any], email: str, action: str,
                       cause: str = "") -> bool:
        """Tell the session's gate, through the relay, that `email`'s control
        ended (`revoke`) or goes on (`renew`). Never raises: a request that
        does not arrive is covered by the gate's own control lease."""
        sender = getattr(self._relay, "send_control", None)
        key = self._s("live_key", "")
        if sender is None or not key or not email or not session.get("id"):
            return False
        try:
            request = mint_control(key, {
                "session_id": str(session.get("id")),
                "tenant_id": str(session.get("tenant_id")),
                "task_id": str(session.get("task_id")),
                "attempt_id": str(session.get("attempt_id")),
                "generation": int(session.get("generation") or 0),
                "email": email,
                "action": action,
                "cause": cause if action == CONTROL_REVOKE else "",
            }, now=self._clock())
            return bool(sender(request))
        except Exception as exc:  # noqa: BLE001 - best effort; the gate's lease is the backstop
            log.warning("live relay control %s for session=%s failed (%s)", action,
                        session.get("id"), type(exc).__name__)
            return False

    def _tell_gate(self, plan: _Plan) -> None:
        """After a commit: what changed about control, to the gate (module
        docstring). A session closed just now is dropped at the relay
        instead, and its gate releases control when the tunnel closes."""
        if plan.session is None or plan.session.get("state") != "open":
            return
        state = plan.state
        if state.get("state") != "open":
            self.close_relay(str(plan.session.get("id")))
            return
        for email, cause in plan.ended:
            self._relay_control(state, email, CONTROL_REVOKE, cause)
        current = plan.controller
        if plan.renewed is not None and current is not None and current.get("email") == plan.renewed:
            self._relay_control(state, plan.renewed, CONTROL_RENEW)

    def _settle_ended(self, tenant_id: str, task_id: str) -> int:
        """Settle every open session of a task that has no current one -- its
        attempt ended and `current_lease_id` went with it -- each by its own
        id, so `_settle` closes it and ends its episode (module docstring).
        The number of sessions found open."""
        query = self._db.collection(LIVE_SESSIONS).where(
            filter=FieldFilter("task_id", "==", task_id))
        found = 0
        for snap in query.stream():
            doc = snap.to_dict() or {}
            if doc.get("tenant_id") != tenant_id or doc.get("state") != "open" or not doc.get("id"):
                continue
            found += 1
            try:
                self._transact(tenant_id, task_id, None, session_id=str(doc["id"]))
            except NotFound:
                continue
        return found

    def _close_stale(self, tenant_id: str, task_id: str, session_id: str) -> None:
        """Settle `session_id` -- which closes it, with its audit, when its
        attempt no longer holds the lease -- and tell the relay either way:
        `_transact` already has when it closed it just now."""
        try:
            plan, _ = self._transact(tenant_id, task_id, None, session_id=session_id)
        except NotFound:
            plan = None
        if plan is None or plan.session_update.get("state") != "closed":
            self.close_relay(session_id)

    def _close_others(self, tenant_id: str, task_id: str, session_id: str) -> None:
        query = self._db.collection(LIVE_SESSIONS).where(
            filter=FieldFilter("task_id", "==", task_id))
        for snap in query.stream():
            doc = snap.to_dict() or {}
            if (doc.get("id") != session_id and doc.get("tenant_id") == tenant_id
                    and doc.get("state") == "open"):
                self._close_stale(tenant_id, task_id, str(doc.get("id")))

    # -- reading and settling a session -----------------------------------

    def _load(self, get: Callable[[Any], Any], tenant_id: str, task_id: str,
              session_id: str | None) -> tuple[dict, dict | None, Any, dict | None]:
        """The task, the lease the session is judged by, the session's ref and
        the session, through `get` (a transaction's, or a plain read).

        With `session_id`, THAT session (a socket's own) and the lease it was
        opened under, so a session left behind by an earlier attempt is seen
        to have ended. Without, the session of the task's current attempt.
        Another tenant's task is a 404.
        """
        task_snap = _snapshot(get(self._db.collection(TASKS).document(task_id)))
        task = task_snap.to_dict() if task_snap.exists else None
        if task is None or task.get("tenant_id") != tenant_id:
            raise NotFound(f"task {task_id!r} not found")

        def lease_of(lease_id: Any) -> dict | None:
            if not lease_id:
                return None
            snap = _snapshot(get(self._db.collection(LEASES).document(str(lease_id))))
            return snap.to_dict() if snap.exists else None

        if session_id is None:
            lease = lease_of(task.get("current_lease_id"))
            attempt_id = (lease or {}).get("attempt_id")
            if not attempt_id:
                return task, lease, None, None
            session_id = session_id_for(str(attempt_id))
        else:
            lease = None
        ref = self._db.collection(LIVE_SESSIONS).document(session_id)
        snap = _snapshot(get(ref))
        session = snap.to_dict() if snap.exists else None
        if session is not None and (
            session.get("tenant_id") != tenant_id or session.get("task_id") != task_id
        ):
            session = None
        if session is not None and lease is None:
            lease = lease_of(session.get("lease_id"))
        return task, lease, ref, session

    def _closing_cause(self, task: Mapping[str, Any], lease: Mapping[str, Any] | None,
                       session: Mapping[str, Any], now: datetime) -> str | None:
        """Why an open session must close now, or None (invariant 5)."""
        if task.get("cancel_requested") or task.get("state") == TaskState.CANCELLED.value:
            return "cancelled"
        if (
            task.get("state") == TaskState.PARKED.value
            and task.get("park_reason") == ParkReason.HUMAN_REQUIRED.value
        ):
            return "hold_expired"
        attempt = AttemptTuple(
            str(session.get("tenant_id")), str(session.get("task_id")),
            str(session.get("attempt_id")), str(session.get("lease_id")),
            int(session.get("generation") or 0),
        )
        if task.get("state") != TaskState.RUNNING.value or not _lease_is_live(
            dict(task), dict(lease) if lease else None, attempt, now
        ):
            return "attempt_ended"
        return None

    def _lapse_cause(self, plan: _Plan) -> str | None:
        """Why the current controller's control has ended by itself (§4.2)."""
        current = plan.controller
        if current is None:
            return None
        renew_by = current.get("renew_by")
        if isinstance(renew_by, datetime) and renew_by < plan.now:
            return "renew_lapsed"
        idle = int(self._s("control_idle_seconds", 300))
        last = current.get("last_input_at") or current.get("since")
        if isinstance(last, datetime) and (plan.now - last).total_seconds() > idle:
            return "idle"
        wait = plan.wait
        deadline = wait.get("deadline") if wait else None
        if isinstance(deadline, datetime) and deadline < plan.now:
            return "hold_expired"
        return None

    def _settle(self, plan: _Plan, lease: Mapping[str, Any] | None) -> None:
        if plan.session is None or plan.state.get("state") != "open":
            return
        cause = self._closing_cause(plan.task, lease, plan.state, plan.now)
        if cause is not None:
            plan.close(cause)
            return
        lapse = self._lapse_cause(plan)
        if lapse is not None:
            plan.end_control(lapse)

    def _transact(self, tenant_id: str, task_id: str,
                  change: Callable[[_Plan], Any] | None,
                  session_id: str | None = None) -> tuple[_Plan, Any]:
        """Read the task, its lease and its session; settle what has lapsed;
        apply `change`; write everything in one transaction.

        `change` is not called on a session that is missing or closed; the
        closing writes are committed and the caller decides what to say.
        An error raised by `change` rolls back everything, settling included.
        """
        now = self._now()

        @firestore.transactional
        def _apply(txn: Any) -> tuple[_Plan, Any]:
            task, lease, ref, session = self._load(txn.get, tenant_id, task_id, session_id)
            plan = _Plan(db=self._db, task=task, session=session, session_ref=ref, now=now)
            self._settle(plan, lease)
            result = None
            if change is not None and session is not None and plan.state.get("state") == "open":
                result = change(plan)
            plan.flush(txn)
            return plan, result

        plan, result = _apply(self._db.transaction())
        # Committed: a closed session is dropped at the relay (§5.11); an end
        # or a renewal of control is told to the gate (CONTROL-LAPSE).
        self._tell_gate(plan)
        for detail in plan.resolved:
            log_funnel(plan.task, detail)
        return plan, result

    def _needs_settling(self, tenant_id: str, task_id: str, session_id: str) -> bool:
        """A cheap, non-transactional look: is there anything to settle?"""
        task, lease, ref, session = self._load(lambda r: r.get(), tenant_id, task_id, session_id)
        if session is None or session.get("state") != "open":
            return False
        plan = _Plan(db=self._db, task=task, session=session, session_ref=ref, now=self._now())
        return (self._closing_cause(task, lease, session, plan.now) is not None
                or self._lapse_cause(plan) is not None)

    # -- who may do what (§5.1) ---------------------------------------------

    def _rights(self, task: Task, plan: _Plan, email: str, owner: str | None) -> dict[str, Any]:
        """`LiveYou`: what this caller may do. Every member may watch (§5.1);
        a caller who can see the task is a member, so watching is not a field."""
        email = email.strip().lower()
        is_owner = owner is None or owner == email
        waiting = plan.wait is not None
        opened = bool(plan.state.get("open_to_members"))
        current = plan.controller
        open_ = plan.state.get("state") == "open"
        may_take = open_ and (is_owner or (waiting and opened))
        return {
            "email": email,
            "can_control": bool(may_take),
            "can_preempt": bool(open_ and owner is not None and owner == email and current
                                is not None and current.get("email") != email),
            "can_open": bool(open_ and owner is not None and owner == email),
            "can_switch_device": bool(open_ and current is not None
                                      and current.get("email") == email),
        }

    def _view(self, task: Task, plan: _Plan | None, email: str, owner: str | None
              ) -> dict[str, Any]:
        """`LiveRead`. `session` is null until a session exists for the
        task's current attempt; a closed one is still served, with its
        `closed_reason`, so the tab can say why the browser went away."""
        live_browser = profile_is_live(getattr(task, "runner_profile", None))
        if plan is None or plan.session is None:
            return {"live_browser": live_browser, "session": None,
                    "browser": self._browser_view(task, None) if live_browser else None}
        state = plan.state
        current = plan.controller
        wait = plan.wait
        return {
            "live_browser": live_browser,
            "browser": self._browser_view(task, state) if live_browser else None,
            "session": {
                "session_id": state.get("id"),
                "state": "open" if state.get("state") == "open" else "closed",
                "closed_reason": state.get("close_cause"),
                "origin": clean_origin(state.get("origin")),
                "human_wait": None if wait is None else {
                    k: _iso(wait.get(k)) for k in ("reason", "expect", "requested_at", "deadline")
                },
                "controller": None if current is None else {
                    "email": current.get("email"),
                    "since": _iso(current.get("since")),
                    "renew_by": _iso(current.get("renew_by")),
                },
                "open_to_members": bool(state.get("open_to_members")),
                "device": clean_device(state.get("device")),
                "presets": [dict(p) for p in LIVE_PRESETS],
                "you": self._rights(task, plan, email, owner),
                "agent_connected_at": _iso(_stored_time(state.get("agent_connected_at"))),
                "agent_connections": _stored_count(state.get("agent_connections")),
                "first_frame_at": _iso(_stored_time(state.get("first_frame_at"))),
            },
        }

    def _browser_view(self, task: Task, state: Mapping[str, Any] | None) -> dict[str, Any]:
        """`LiveBrowserTool`: the task's choice, and what the gate last
        reported for the current attempt's session (`record_report`)."""
        raw = (getattr(task, "input", None) or {}).get(BROWSER_TOOL_INPUT_KEY)
        selected = raw if raw in BROWSER_TOOL_CHOICES else "auto"
        reported = clean_browser((state or {}).get("browser"))
        # A stored report is checked again on the way out, as every field is:
        # an `at` read back from Firestore is an aware datetime already.
        tools = reported["tools"] if reported else None
        used = reported["tool_last_used"] if reported else None
        egress = reported["egress"] if reported else None
        if tools is not None:
            enabled, reason = tools["jev"]["enabled"], tools["jev"]["reason"]
        else:
            enabled = False
            reason = "not_selected" if selected in ("playwright", "dev-browser") \
                else self._jev_unavailable(task)
        scope = None
        if enabled:
            # Whose key jev runs on: the resolution the key page serves
            # (KEYS-API), asked only while jev is registered.
            scope = task_key_scope(self._db, self._store, task.tenant_id, task.submitted_by,
                                   TYPESAFE_PROVIDER, now=self._now)
        return {
            "tool_selected": selected,
            "tools_available": list(tools["tools_available"]) if tools else [],
            "tool_last_used": None if used is None else {"name": used["name"], "at": _iso(used["at"])},
            "jev": {"enabled": enabled, "reason": reason, "key_scope": scope},
            "egress": None if egress is None else {
                **egress,
                "country": (str(self._s("browser_egress_country", "us")) or None)
                if egress["mode"] == "residential" else None,
            },
        }

    def _jev_unavailable(self, task: Task) -> str | None:
        """Why the task's workspace cannot run jev, before the runner has
        reported what it registered (JEV-OFF, archived issue 1345): `no_route` for an
        internal backend with the tailnet egress off, `no_key` for TypeSafe
        with no key for the submitter or the tenant, else None. The backend
        is read as the dispatcher reads it -- unreadable is the default."""
        try:
            judgment = JudgmentSettings(self._db, now=self._now, mac=settings_mac(self._settings))
            backend = judgment.read(task.tenant_id)["judgment_backend"]
        except Exception as exc:  # noqa: BLE001 - a read never fails on this, as dispatch does not
            log.warning("jev settings for tenant=%s could not be read (%s); the default "
                        "backend is assumed", task.tenant_id, type(exc).__name__)
            backend = DEFAULT_BACKEND
        key = backend == TYPESAFE_BACKEND and task_key_scope(
            self._db, self._store, task.tenant_id, task.submitted_by, TYPESAFE_PROVIDER,
            now=self._now) is not None
        return unavailable_code(backend, typesafe_key=key, internal_enabled=bool(
            str(self._s("internal_decision_api_url", "") or "").strip()))

    def _task(self, tenant_id: str, task_id: str, submitted_by: str | None) -> Task:
        # The tenant read first: another tenant's task is a 404 (§5.2 step 2).
        return self._store.get_task(tenant_id, task_id, submitted_by=submitted_by)

    # -- the routes ------------------------------------------------------------

    def view(self, tenant_id: str, task_id: str, *, email: str,
             submitted_by: str | None) -> dict[str, Any]:
        task = self._task(tenant_id, task_id, submitted_by)
        owner = control_owner(task, self._db)
        plan, _ = self._transact(tenant_id, task_id, None)
        self._settle_if_ended(task, plan)
        return self._view(task, plan, email, owner)

    def _settle_if_ended(self, task: Task, plan: _Plan) -> None:
        """No current session on a live-browser task: settle the ones its
        ended attempts left open (`_settle_ended`)."""
        if plan.session is None and profile_is_live(getattr(task, "runner_profile", None)):
            self._settle_ended(plan.task["tenant_id"], plan.task["id"])

    def viewer_ticket(self, tenant_id: str, task_id: str, *, email: str,
                      submitted_by: str | None) -> dict[str, Any]:
        key = self._require_key()
        task = self._task(tenant_id, task_id, submitted_by)
        plan, _ = self._transact(tenant_id, task_id, None)
        self._settle_if_ended(task, plan)
        self._require_open(plan)
        seconds = ticket_seconds(ROLE_VIEWER, self._s("live_viewer_ticket_seconds", 30))
        state = plan.state
        ticket = mint_ticket(key, {
            "session_id": state["id"],
            "tenant_id": tenant_id,
            "task_id": task_id,
            "attempt_id": state.get("attempt_id"),
            "generation": state.get("generation"),
            "role": ROLE_VIEWER,
            "email": email.strip().lower(),
            "exp": int(self._clock()) + seconds,
        })
        return {
            "ticket": ticket,
            "session_id": state["id"],
            "expires_in": seconds,
            # The socket's address carries the session id and nothing else;
            # the ticket goes in its first message (§5.2).
            "socket_path": socket_path(str(state["id"])),
        }

    def control_ticket(self, admission: Admission, granted: bool) -> str:
        """The relay's word that this viewer now holds control, or no longer
        does (§4.2): a `control` or `release` ticket for this person, session
        and generation, sent on the viewer's own connection."""
        role = ROLE_CONTROL if granted else ROLE_RELEASE
        return mint_ticket(self._require_key(), {
            "session_id": admission.session_id,
            "tenant_id": admission.tenant_id,
            "task_id": admission.task_id,
            "attempt_id": admission.attempt_id,
            "generation": admission.generation,
            "role": role,
            "email": admission.email,
            "exp": int(self._clock()) + TICKET_MAX_SECONDS[role],
        })

    @staticmethod
    def _require_open(plan: _Plan) -> None:
        if plan.session is None:
            raise LiveSessionClosed("this task has no live browser session open")
        if plan.state.get("state") != "open":
            raise LiveSessionClosed(
                f"this task's live session is closed ({plan.state.get('close_cause')})"
            )

    def take(self, tenant_id: str, task_id: str, *, email: str, submitted_by: str | None,
             preempt: bool = False, confirmed_mismatch: ConfirmedMismatch | None = None,
             ) -> dict[str, Any]:
        task = self._task(tenant_id, task_id, submitted_by)
        tenant = self._store.get_tenant(tenant_id)
        if tenant is None or not fresh_membership(self._authenticator, email, tenant):
            # Removed from the tenant since the cached answer: the same 404 as
            # a stranger gets (§5.2 step 2).
            raise NotFound(f"task {task_id!r} not found")
        owner = control_owner(task, self._db)
        who = email.strip().lower()
        renew = int(self._s("live_control_renew_seconds", 60))
        idle = int(self._s("control_idle_seconds", 300))

        def change(plan: _Plan) -> None:
            rights = self._rights(task, plan, who, owner)
            current = plan.controller
            if current is not None and current.get("email") == who:
                plan.session_update["controller"] = {**current, "renew_by": plan.now
                                                     + timedelta(seconds=renew)}
                plan.renewed = who
                return
            if not rights["can_control"]:
                raise ControlNotEligible(
                    "you may watch this browser but not control it: control is its "
                    "submitter's, unless they opened it to the tenant while the agent "
                    "asks for help"
                )
            if current is not None:
                if not (preempt and rights["can_preempt"]):
                    raise ControlHeld(
                        f"{current.get('email')} is in control; one person at a time",
                        detail={"controller": current.get("email"),
                                "may_preempt": rights["can_preempt"]},
                    )
                plan.end_control("preempted")
            episode = new_id("lc")
            controller = {
                "email": who,
                "since": plan.now,
                "renew_by": plan.now + timedelta(seconds=renew),
                "last_input_at": plan.now,
                "episode_id": episode,
                "keys": 0,
                "pointers": 0,
            }
            plan.session_update["controller"] = controller
            taken: dict[str, Any] = {"episode_id": episode, "requested": plan.wait is not None}
            if confirmed_mismatch is not None:
                # §5.7 item 2: what the person confirmed past, both names.
                taken["confirmed_mismatch"] = confirmed_mismatch.model_dump()
            plan.audit("control_taken", who, taken)
            plan.events.append((EventType.HUMAN_CONTROL_TAKEN,
                                {"email": who, "episode_id": episode,
                                 "requested": plan.wait is not None}, None))
            plan.set_wait_controller({"email": who, "since": plan.now},
                                     self._extended_deadline(plan, idle))
            if plan.wait is not None:  # the hand-off funnel (handoff.FUNNEL_MILESTONES)
                plan.task_update["human_wait"] = first_time(plan.wait, "control_taken_at", plan.now)

        plan, _ = self._transact(tenant_id, task_id, change)
        self._require_open(plan)
        return self._view(task, plan, who, owner)

    def _extended_deadline(self, plan: _Plan, idle: int) -> datetime | None:
        """§4.3: control moves the hold's deadline to min(now + idle, the
        request + `human_hold_max_seconds`, the attempt's own deadline), and
        never earlier than it already was."""
        wait = plan.wait
        if wait is None:
            return None
        return extended_deadline(
            plan.now, plan.task, wait, seconds=idle,
            max_seconds=int(self._s("human_hold_max_seconds", HUMAN_HOLD_MAX_SECONDS)))

    def watched(self, admission: Admission) -> bool:
        """HANDOFF-POLICY: a viewer is connected to this session, so the open
        hand-off's hold moves to now + `human_unwatched_seconds`, capped at
        the request + `human_hold_max_seconds` and the attempt's deadline
        (§4.3). Called by the viewer socket on join and every
        `live_watch_flush_seconds`; the worker reads the deadline on its poll.

        True when the deadline was written. False, writing nothing, when no
        hand-off of this session's attempt is open or the session is not this
        socket's open one. A cheap read first, so a socket on a task nobody
        asked for help on costs no transaction.

        A hold past its deadline IS revived while it is still open (LB-RETURN).
        It was not ("the worker may already be parking"), and the live-browser
        acceptance group parked on every run from 2026-10-14 00:24Z with its
        viewer connected. The hold ends when the worker RESOLVES it, and
        `HandoffService.resolve` answers "revived", writing nothing, to an
        expiry whose deadline has moved since the worker read it. Whichever transaction commits first
        decides: the viewer's keeps the hold; the worker's clears the wait,
        and this writes nothing."""
        snap = self._db.collection(TASKS).document(admission.task_id).get()
        task = snap.to_dict() if snap.exists else None
        if not task or not isinstance(task.get("human_wait"), dict):
            return False
        unwatched = int(self._s("human_unwatched_seconds", HUMAN_UNWATCHED_SECONDS))
        cap = int(self._s("human_hold_max_seconds", HUMAN_HOLD_MAX_SECONDS))

        def change(plan: _Plan) -> bool:
            wait = plan.wait
            if (
                wait is None
                or plan.state.get("id") != admission.session_id
                or plan.state.get("generation") != admission.generation
                or wait.get("attempt_id") != plan.state.get("attempt_id")
            ):
                return False
            deadline = extended_deadline(plan.now, plan.task, wait, seconds=unwatched,
                                         max_seconds=cap)
            if deadline is None:
                return False
            plan.task_update["human_wait"] = {**first_time(wait, "first_viewer_at", plan.now),
                                              "deadline": deadline, "watched_at": plan.now}
            return True

        _, moved = self._transact(admission.tenant_id, admission.task_id, change,
                                  session_id=admission.session_id)
        return bool(moved)

    def _controller_change(self, tenant_id: str, task_id: str, email: str,
                           submitted_by: str | None, change: Callable[[_Plan, dict], None]
                           ) -> dict[str, Any]:
        task = self._task(tenant_id, task_id, submitted_by)
        owner = control_owner(task, self._db)
        who = email.strip().lower()

        def guarded(plan: _Plan) -> bool:
            current = plan.controller
            if current is None or current.get("email") != who:
                # Not raised here: settling may have just ended this person's
                # control (a lapse), and that end must commit with its audit.
                return False
            change(plan, current)
            return True

        plan, held = self._transact(tenant_id, task_id, guarded)
        self._require_open(plan)
        if not held:
            raise NotController("you are not in control of this browser")
        return self._view(task, plan, who, owner)

    def renew(self, tenant_id: str, task_id: str, *, email: str,
              submitted_by: str | None) -> dict[str, Any]:
        renew = int(self._s("live_control_renew_seconds", 60))

        def change(plan: _Plan, current: dict) -> None:
            plan.session_update["controller"] = {
                **current, "renew_by": plan.now + timedelta(seconds=renew)}
            # The gate's control lease is renewed with it (CONTROL-LAPSE).
            plan.renewed = current.get("email")

        return self._controller_change(tenant_id, task_id, email, submitted_by, change)

    def return_control(self, tenant_id: str, task_id: str, *, email: str,
                       submitted_by: str | None) -> dict[str, Any]:
        who = email.strip().lower()

        def change(plan: _Plan, current: dict) -> None:
            plan.end_control("returned")
            if plan.task.get("state") == TaskState.RUNNING.value:
                # LB-RETURN: the worker may have judged the hold expired on a
                # read from before this person came, and be parking now. Its
                # park reads this and re-queues instead (handoff.py).
                plan.task_update["metadata"] = returned_mark(plan.task, plan.state, by=who,
                                                             now=plan.now)
            if plan.task.get("human_wait") is not None:
                # §4.2 step 3: the hand-off is over; one shape for both writers.
                plan.resolve = True
                plan.resolve_by = who

        try:
            return self._controller_change(tenant_id, task_id, email, submitted_by, change)
        except (LiveSessionClosed, NotController):
            resumed = self._return_to_parked(tenant_id, task_id, who, submitted_by)
            if resumed is None:
                raise
            return resumed

    def _return_to_parked(self, tenant_id: str, task_id: str, who: str,
                          submitted_by: str | None) -> dict[str, Any] | None:
        """LB-RETURN: the park landed while `who` was in control, so their
        Return control is their "I'm ready" (`handoff.ready_writes`):
        PARKED(HUMAN_REQUIRED) -> READY, nothing leased here.

        Only for the attempt that parked -- its session at the task's current
        generation, so a return on an earlier attempt's session answers no
        later park -- and only for the person who held control of it when it
        ended. None, writing nothing, otherwise: the caller's refusal stands,
        and a second return finds the task READY and is refused the same way.
        """
        task = self._task(tenant_id, task_id, submitted_by)
        counted = (task.metadata or {}).get(HUMAN_HANDOFFS_METADATA_KEY)
        attempt_id = counted.get("attempt_id") if isinstance(counted, dict) else None
        if (
            task.state != TaskState.PARKED
            or task.park_reason != ParkReason.HUMAN_REQUIRED
            or not isinstance(attempt_id, str)
            or not attempt_id
        ):
            return None
        session_id = session_id_for(attempt_id)
        # Settled first: closing the session ends this person's control and
        # records their episode, which is what the check below reads.
        self._transact(tenant_id, task_id, None, session_id=session_id)
        task_ref = self._db.collection(TASKS).document(task_id)
        session_ref = self._db.collection(LIVE_SESSIONS).document(session_id)
        now = self._now()

        @firestore.transactional
        def _apply(txn: Any) -> bool:
            snap = _snapshot(txn.get(task_ref))
            data = snap.to_dict() if snap.exists else None
            session_snap = _snapshot(txn.get(session_ref))
            session = session_snap.to_dict() if session_snap.exists else None
            if data is None or session is None or data.get("tenant_id") != tenant_id:
                return False
            if (
                session.get("tenant_id") != tenant_id
                or session.get("task_id") != task_id
                or session.get("generation") != data.get("current_generation")
            ):
                return False
            current = session.get("controller")
            ended = session.get("ended_episodes")
            last = ended[-1] if isinstance(ended, list) and ended else None
            held = (current if isinstance(current, dict) else last if isinstance(last, dict)
                    else None)
            if held is None or str(held.get("email") or "").strip().lower() != who:
                return False
            try:
                ready_writes(txn, self._db, {**data, "id": task_id}, email=who, now=now,
                             reason="human_returned")
            except ApiError:
                return False
            return True

        if not _apply(self._db.transaction()):
            return None
        log.info("a return after the hand-off parked re-queued the task", extra={
            "event": "live_return_requeued", "task_id": task_id, "tenant_id": tenant_id,
            "attempt_id": attempt_id})
        return self._view(task, None, who, control_owner(task, self._db))

    def set_device(self, tenant_id: str, task_id: str, *, email: str,
                   submitted_by: str | None, raw: bytes) -> dict[str, Any]:
        """The person in control chooses the device (§6.1, Q13; LB-DEV-B).

        Their control is checked, and the choice audited, in one transaction
        (`_controller_change`: 409 `not_controller` for anyone else, as renew
        and return answer); then the choice goes to the relay, which hands it
        to the session's gate. The answer is the session as it is: `device`
        is what the gate last REPORTED, and changes when the gate reports the
        new one, which the console's next read shows.

        The task is read before the body is: another tenant's member gets the
        same 404 on this route as on every other, whatever they sent."""
        self._task(tenant_id, task_id, submitted_by)
        request: SetDevice = parse_body(SetDevice, raw)
        preset = live_preset(request.preset)
        if preset is None:
            raise ValidationFailed(
                f"{request.preset!r} is not a device preset; choose one of "
                f"{[p['name'] for p in LIVE_PRESETS]}")
        if request.touch and not preset["mobile"]:
            raise ValidationFailed(f"the {preset['name']} preset has no touch")
        key = self._require_key()
        sender = getattr(self._relay, "send_device", None)
        if sender is None:
            raise LiveUnavailable("this deployment has no live relay to send the device to")
        choice = {"preset": preset["name"], "orientation": request.orientation,
                  "touch": request.touch}

        def change(plan: _Plan, current: dict) -> None:
            plan.audit("device_requested", email.strip().lower(), dict(choice))

        view = self._controller_change(tenant_id, task_id, email, submitted_by, change)
        snap = self._db.collection(LIVE_SESSIONS).document(str(view["session"]["session_id"])).get()
        state = snap.to_dict() if snap.exists else {}
        sent = sender(mint_device(key, {
            "session_id": state.get("id"),
            "tenant_id": tenant_id,
            "task_id": task_id,
            "attempt_id": state.get("attempt_id"),
            "generation": state.get("generation"),
            **choice,
        }, now=self._clock()))
        if not sent:
            raise LiveUnavailable(
                "the browser's gate could not be reached to change the device; try again")
        return view

    def open_to_members(self, tenant_id: str, task_id: str, *, email: str,
                        submitted_by: str | None) -> dict[str, Any]:
        task = self._task(tenant_id, task_id, submitted_by)
        owner = control_owner(task, self._db)
        who = email.strip().lower()

        def change(plan: _Plan) -> None:
            if owner is None or owner != who:
                raise ControlNotEligible(
                    "only the task's submitter may open control to the tenant"
                )
            if not plan.task.get(TASK_OPEN_TO_MEMBERS):
                # On the task too, so every later attempt's session starts
                # open (QA12-11): the setting is the task's, not one attempt's.
                plan.task_update.update({TASK_OPEN_TO_MEMBERS: True, TASK_OPENED_BY: who})
            if plan.state.get("open_to_members"):
                return
            plan.session_update.update({"open_to_members": True,
                                        "opened_to_members_by": who})
            plan.audit("control_opened_to_members", who, {})

        plan, _ = self._transact(tenant_id, task_id, change)
        self._require_open(plan)
        return self._view(task, plan, who, owner)

    def close_to_members(self, tenant_id: str, task_id: str, *, email: str,
                         submitted_by: str | None) -> dict[str, Any]:
        """The submitter turns "Let any member take control" off again, for
        this attempt and every later one (owner decision 2026-10-13, QA12-11).
        Audited. A member who holds control now keeps it until they return
        it or it lapses -- the submitter can take it over (`can_preempt`) --
        so turning it off never yanks the screen from someone mid-sign-in."""
        task = self._task(tenant_id, task_id, submitted_by)
        owner = control_owner(task, self._db)
        who = email.strip().lower()

        def change(plan: _Plan) -> None:
            if owner is None or owner != who:
                raise ControlNotEligible(
                    "only the task's submitter may close control to the tenant"
                )
            if plan.task.get(TASK_OPEN_TO_MEMBERS):
                plan.task_update.update({TASK_OPEN_TO_MEMBERS: False, TASK_OPENED_BY: None})
            if not plan.state.get("open_to_members"):
                return
            plan.session_update.update({"open_to_members": False,
                                        "opened_to_members_by": None})
            plan.audit("control_closed_to_members", who, {})

        plan, _ = self._transact(tenant_id, task_id, change)
        self._require_open(plan)
        return self._view(task, plan, who, owner)

    def audit_entries(self, tenant_id: str, task_id: str, *, submitted_by: str | None,
                      limit: int = 500) -> list[dict[str, Any]]:
        self._task(tenant_id, task_id, submitted_by)
        rows = []
        # Equality on the task only: a single-field index, no composite needed.
        query = self._db.collection(LIVE_AUDIT).where(filter=FieldFilter("task_id", "==", task_id))
        for snap in query.stream():
            doc = snap.to_dict() or {}
            if doc.get("tenant_id") != tenant_id:
                continue
            rows.append({k: _iso(v) for k, v in doc.items()})
        rows.sort(key=lambda r: (str(r.get("at")), str(r.get("id"))))
        return rows[-limit:]

    # -- the socket (§5.2) ---------------------------------------------------

    def admit(self, auth: Any, session_id: str, ticket: Any, *, submitted_by: str | None
              ) -> Admission:
        """Every check of §5.2 for one socket on `/v1/live/{session_id}/stream`.
        Any refusal is NotFound, so a foreign session, a foreign ticket and a
        closed session read the same.

        The task is the one the VERIFIED ticket names; the caller must reach it
        exactly as every live route reaches a task (their own tenant, and a
        personal workspace's member scope through `submitted_by`), and the
        session must be that task's current one, open, at the ticket's
        generation (invariant 5)."""
        refused = NotFound(f"live session {session_id!r} not found")
        try:
            claims = verify_ticket(self._keys, ticket, now=self._clock())
        except TicketRefused:
            raise refused from None
        email = (auth.email or "").strip().lower()
        task_id = claims.get("task_id")
        if (
            claims.get("role") != ROLE_VIEWER
            or claims.get("session_id") != session_id
            or not isinstance(task_id, str) or not task_id
            or claims.get("tenant_id") != auth.tenant_id
            or str(claims.get("email") or "") != email
        ):
            raise refused
        try:
            task = self._task(auth.tenant_id, task_id, submitted_by)
        except NotFound:
            raise refused from None
        plan, _ = self._transact(auth.tenant_id, task_id, None)
        self._settle_if_ended(task, plan)
        state = plan.state
        if plan.session is None or state.get("id") != session_id or state.get("state") != "open":
            raise refused
        if state.get("generation") != claims.get("generation"):
            # A stale generation, seen: the relay must not keep it either.
            self.close_relay(session_id)
            raise refused
        return Admission(email=email, tenant_id=auth.tenant_id, task_id=task_id,
                         session_id=session_id, attempt_id=str(state.get("attempt_id")),
                         generation=int(state["generation"]), ticket=ticket)

    def recheck(self, admission: Admission) -> bool:
        """§5.2: is this person still a member of the task's tenant? Through
        the ordinary per-group check and its cache, as every request is."""
        tenant = self._store.get_tenant(admission.tenant_id)
        if tenant is None:
            return False
        try:
            return bool(self._authenticator.is_tenant_member(admission.email, tenant))
        except ApiError:
            # The directory did not answer: not a refusal, ask again next time.
            return True

    def status(self, admission: Admission) -> dict[str, Any]:
        """What the socket needs each tick: open or not, and who controls."""
        if self._needs_settling(admission.tenant_id, admission.task_id, admission.session_id):
            self._transact(admission.tenant_id, admission.task_id, None,
                           session_id=admission.session_id)
        snap = self._db.collection(LIVE_SESSIONS).document(admission.session_id).get()
        session = snap.to_dict() if snap.exists else None
        if session is None:
            return {"open": False, "cause": "attempt_ended", "in_control": False}
        current = session.get("controller") if isinstance(session.get("controller"), dict) else None
        return {
            "open": session.get("state") == "open"
            and session.get("generation") == admission.generation,
            "cause": session.get("close_cause"),
            "in_control": bool(current and current.get("email") == admission.email),
            "controller": current.get("email") if current else None,
            "episode_id": current.get("episode_id") if current else None,
        }

    def record_input(self, admission: Admission, *, keys: int, pointers: int,
                     episode_id: str | None = None) -> bool:
        """The controller's input since the last flush: counts for the audit,
        and the hold's deadline moved (§4.3). False when they no longer hold
        control -- or, given `episode_id`, no longer hold THAT episode -- and
        nothing is written: the counts are the ended episode's
        (`record_episode_tail`)."""
        idle = int(self._s("control_idle_seconds", 300))

        def change(plan: _Plan) -> bool:
            current = plan.controller
            if (
                plan.state.get("id") != admission.session_id
                or current is None
                or current.get("email") != admission.email
                or (episode_id is not None and current.get("episode_id") != episode_id)
            ):
                return False
            plan.session_update["controller"] = {
                **current,
                "last_input_at": plan.now,
                "keys": int(current.get("keys") or 0) + keys,
                "pointers": int(current.get("pointers") or 0) + pointers,
            }
            deadline = self._extended_deadline(plan, idle)
            if deadline is not None:
                plan.set_wait_controller(plan.wait.get("controller") if plan.wait else None,
                                         deadline)
            if plan.wait is not None and keys + pointers > 0:  # handoff.FUNNEL_MILESTONES
                plan.task_update["human_wait"] = first_time(plan.wait, "first_input_at", plan.now)
            return True

        _, held = self._transact(admission.tenant_id, admission.task_id, change,
                                 session_id=admission.session_id)
        return bool(held)

    def record_episode_tail(self, admission: Admission, episode_id: str, *, keys: int,
                            pointers: int) -> bool:
        """Input this socket counted in an episode that has since ENDED, added
        to that episode's `control_returned`/`control_ended` entry and its
        `human_control_returned` event (LB-POLISH, part of archived issue 1030).

        A Return press is an HTTP request; the counts are on the socket, which
        flushes them in batches (`live_input_flush_seconds`). MEASURED
        2026-10-13 on task_1f28d5bfa5a14f618f83: two episodes in which a
        person typed and then pressed Return reported `keys: 0`, because the
        last batch -- the typing -- was dropped when the socket saw control
        end. The ended episode's entry ids are on the session
        (`ended_episodes`, written by `_Plan.end_control`), so the tail lands
        on exactly that episode's entries. Only this person's episode, on this
        socket's session; False, and nothing written, otherwise. Counts only,
        as everywhere: no keysym is read."""
        if keys <= 0 and pointers <= 0:
            return False
        session_ref = self._db.collection(LIVE_SESSIONS).document(admission.session_id)

        @firestore.transactional
        def _apply(txn: Any) -> bool:
            snap = _snapshot(txn.get(session_ref))
            session = snap.to_dict() if snap.exists else None
            ended = (session or {}).get("ended_episodes")
            match = next(
                (e for e in (ended if isinstance(ended, list) else [])
                 if isinstance(e, dict) and e.get("episode_id") == episode_id
                 and e.get("email") == admission.email),
                None,
            )
            if match is None or (session or {}).get("task_id") not in (None, admission.task_id):
                return False
            refs = []
            if match.get("event_id"):
                refs.append(self._db.collection(TASKS).document(admission.task_id)
                            .collection(EVENTS).document(str(match["event_id"])))
            if match.get("audit_id"):
                refs.append(self._db.collection(LIVE_AUDIT).document(str(match["audit_id"])))
            docs = []
            for ref in refs:  # every read before any write, as a transaction requires
                found = _snapshot(txn.get(ref))
                if found.exists:
                    docs.append((ref, found.to_dict() or {}))
            for ref, doc in docs:
                detail = dict(doc.get("detail") or {})
                detail["keys"] = int(detail.get("keys") or 0) + keys
                detail["pointer_events"] = int(detail.get("pointer_events") or 0) + pointers
                txn.update(ref, {"detail": detail})
            return bool(docs)

        return bool(_apply(self._db.transaction()))

    def end_control(self, admission: Admission, cause: str, *, keys: int = 0,
                    pointers: int = 0) -> bool:
        """End this person's control with `cause` (a socket's membership lapsed)."""

        def change(plan: _Plan) -> bool:
            current = plan.controller
            if (
                plan.state.get("id") != admission.session_id
                or current is None
                or current.get("email") != admission.email
            ):
                return False
            plan.end_control(cause, keys=keys, pointers=pointers)
            return True

        _, ended = self._transact(admission.tenant_id, admission.task_id, change,
                                  session_id=admission.session_id)
        return bool(ended)

    def record_report(self, admission: Admission, report: Mapping[str, Any]) -> bool:
        """The gate's report (`parse_report`), on the session this socket was
        admitted to: written only while that session is open in the socket's
        generation, and only when it changed. Not audited: it is what the
        page is, not something a person did (§5.8). True when written."""
        ref = self._db.collection(LIVE_SESSIONS).document(admission.session_id)
        snap = ref.get()
        session = snap.to_dict() if snap.exists else None
        if (session is None or session.get("state") != "open"
                or session.get("generation") != admission.generation):
            return False
        origin, device = clean_origin(report.get("origin")), clean_device(report.get("device"))
        update: dict[str, Any] = {}
        if session.get("origin") != origin or session.get("device") != device:
            update.update({"origin": origin, "device": device})
        agent = clean_agent(report.get("agent"))
        if agent is not None:
            # The FIRST connection is kept: a relaunched gate that has not
            # seen the agent again does not make it a stranger.
            first = session.get("agent_connected_at") or agent["connected_at"]
            frame = session.get("first_frame_at") or agent["first_frame_at"]
            for key, value in (("agent_connected_at", first), ("agent_connections", agent["connections"]),
                               ("first_frame_at", frame)):
                if session.get(key) != value:
                    update[key] = value
        browser = clean_browser(report.get("browser"))
        if browser is not None and session.get("browser") != browser:
            update["browser"] = browser
        ready = self._ready_to_first_frame(session, update)
        if not update:
            return False
        ref.update({**update, "reported_at": self._now()})
        if ready is not None:
            write_audit(None, self._db, session, "ready_first_frame", email=None,
                        detail={"seconds": ready}, now=self._now())
            handoff_log.info(
                "live ready to first frame task=%s seconds=%.1f", session.get("task_id"), ready,
                extra={"event": READY_FRAME_EVENT, "task_id": session.get("task_id"),
                       "tenant_id": session.get("tenant_id"),
                       "attempt_id": session.get("attempt_id"), "seconds": ready},
            )
        return True

    @staticmethod
    def _ready_to_first_frame(session: Mapping[str, Any], update: dict[str, Any]) -> float | None:
        """LIVE-MEASURE: seconds from the person's "I'm ready" (copied onto the
        resumed attempt's session when it opened) to the first frame its gate
        published -- the picture appearing. Measured once, when the first
        frame is first written, and added to `update`."""
        ready_at, frame = session.get("human_ready_at"), update.get("first_frame_at")
        if (not isinstance(ready_at, datetime) or not isinstance(frame, datetime)
                or session.get("first_frame_at") is not None
                or session.get("ready_to_first_frame_seconds") is not None):
            return None
        seconds = round((frame - ready_at).total_seconds(), 3)
        if seconds < 0:
            return None
        update["ready_to_first_frame_seconds"] = seconds
        return seconds

    def viewer_event(self, admission: Admission, entry: str, detail: Mapping[str, Any]) -> None:
        """`viewer_joined` / `viewer_left`: an entry that records no other
        change, so it is its own write."""
        snap = self._db.collection(LIVE_SESSIONS).document(admission.session_id).get()
        session = snap.to_dict() if snap.exists else {
            "id": admission.session_id, "task_id": admission.task_id,
            "tenant_id": admission.tenant_id, "generation": admission.generation,
        }
        write_audit(None, self._db, session, entry, email=admission.email, detail=detail,
                    now=self._now())


# --------------------------------------------------------------------------
# Per-person rate limits (§5.10), in-process like `ratelimit` itself
# --------------------------------------------------------------------------


class LiveLimits:
    """Viewer tickets per person, and takes per person per task.

    In-process, as `TokenBucketLimiter` is: N instances allow N times this,
    which that module records. Within an instance the settings are its
    figures, divided by its uvicorn workers (`workers`, SWARM_API_WORKERS;
    owner's choice 2026-11-10), because each worker builds its own: one
    worker keeps 30 tickets and 6 takes a minute, two keep 15 and 3 each."""

    def __init__(self, settings: Any, environ: Mapping[str, str] | None = None) -> None:
        from .ratelimit import TokenBucketLimiter
        from .workers import per_worker, per_worker_rate

        tickets = int(getattr(settings, "live_viewer_tickets_per_minute", 30))
        takes = int(getattr(settings, "live_takes_per_minute", 6))
        self.tickets = TokenBucketLimiter(per_worker_rate(tickets / 60.0, environ),
                                          per_worker(tickets, environ))
        self.takes = TokenBucketLimiter(per_worker_rate(takes / 60.0, environ),
                                        per_worker(takes, environ))

    def ticket(self, email: str) -> None:
        self.tickets.check(email.strip().lower())

    def take(self, email: str, task_id: str) -> None:
        self.takes.check(f"{email.strip().lower()}|{task_id}")


def count_input(frame: bytes) -> tuple[int, int]:
    """(keys, pointer events) in one viewer frame, by its first byte only."""
    if not frame:
        return 0, 0
    if frame[0] == RFB_KEY_EVENT:
        return 1, 0
    if frame[0] == RFB_POINTER_EVENT:
        return 0, 1
    return 0, 0


__all__ = [
    "Admission",
    "ControlHeld",
    "ControlNotEligible",
    "LIVE_SESSIONS",
    "LIVE_SESSION_PURPOSE",
    "LiveLimits",
    "LiveService",
    "NotController",
    "HttpRelayCloser",
    "ROLE_CONTROL",
    "ROLE_RELEASE",
    "ROLE_TUNNEL",
    "ROLE_VIEWER",
    "RelayCloser",
    "TicketRefused",
    "count_input",
    "fresh_membership",
    "live_session_message",
    "mint_close",
    "mint_ticket",
    "relay_closer_for",
    "relay_http_url",
    "session_id_for",
    "socket_path",
    "ticket_seconds",
    "verify_ticket",
]


# --------------------------------------------------------------------------
# Recordings and the action timeline (§7), read back for tenant members
# --------------------------------------------------------------------------
#
# LANE LB-SEAM. The console reads `GET .../live/recordings` (Recordings.tsx,
# Theater.tsx), streams a segment from `.../live/recordings/raw?attempt_id=
# &name=` (Recordings.tsx) or `.../attempts/{attempt}/live/recordings/{seq}`
# (Theater.tsx), and reads `.../live/actions` (TheaterTimeline.tsx). No route
# served any of them, so every recording and timeline read as "unserved".
#
# §7: "Members of the task's tenant, through a swarm-api route that checks the
# tenant as §5.2 does and streams the object." The task is read through the
# tenant first (another tenant's is the same 404 as a missing one), and every
# object key is BUILT here from that tenant, that task and a validated attempt
# id and segment number -- a caller never names an object. The relay writes
# the names (`swarm_live.recorder.segment_name`): a 13-digit sequence.

#: The relay's segment names (`swarm_live.recorder._LIVE_NAME`), matched on the
#: part after `.../attempts/`.
_RECORDING = re.compile(r"(?P<a>[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})/live/rec-(?P<seq>[0-9]{13})\.live\.webm")
_ACTIONS = re.compile(r"(?P<a>[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})/live/actions-(?P<seq>[0-9]{13})\.live\.jsonl")
_ATTEMPT_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
#: How many objects one listing of a task's attempts reads. A task's attempts
#: hold logs and outputs as well as recordings; a listing cut short says so
#: (`truncated`) rather than passing for the whole.
RECORDING_SCAN_LIMIT = 5000
#: The action timeline reads at most this many bytes of action logs, newest
#: segments kept: the relay writes up to 20,000 lines a minute.
MAX_ACTION_BYTES = 2 * 1024 * 1024
#: The fields an action line may carry to the console (`swarm_live.recorder.
#: ACTION_FIELDS`, less nothing): the relay already refuses any other.
ACTION_FIELDS = ("kind", "method", "url", "length", "event", "cause", "outcome")
#: One read of a streamed segment.
SEGMENT_CHUNK_BYTES = 1024 * 1024


class RecordingSegmentView(_Wire):
    """One segment, in both of the console's shapes: Recordings.tsx reads
    `name`, `key`, `bytes`, `created_at`; Theater.tsx reads `seq`, `object`,
    `started_at`."""

    attempt_id: str
    seq: int
    name: str
    key: str
    object: str
    bytes: int | None
    created_at: str | None
    #: The object's write time. The relay writes a segment when it closes, so
    #: this is the END of the minute it holds; the relay records no start.
    started_at: str | None


class RecordingsView(_Wire):
    """`GET /v1/tasks/{task_id}/live/recordings`, oldest first."""

    tenant_id: str
    task_id: str
    recordings: list[RecordingSegmentView]
    segments: list[RecordingSegmentView]
    truncated: bool


class LiveActionView(_Wire):
    at: str
    kind: str
    method: str | None = None
    url: str | None = None
    length: int | None = None
    event: str | None = None
    cause: str | None = None
    outcome: str | None = None
    #: Who did it, for an entry from the audit that names a person (§5.8):
    #: the same address `GET .../live/audit` serves the tenant's members.
    by: str | None = None
    #: `by` is the person reading the timeline, so the console says "You".
    you: bool | None = None
    #: A device the person in control chose (`device_requested`): a preset BY
    #: NAME, its orientation, and the touch toggle -- never a size (invariant 10).
    preset: str | None = None
    orientation: str | None = None
    touch: bool | None = None


class LiveActionsView(_Wire):
    """`GET /v1/tasks/{task_id}/live/actions`: one attempt's timeline."""

    attempt_id: str | None
    actions: list[LiveActionView]
    truncated: bool


def _attempts_prefix(tenant_id: str, task_id: str) -> str:
    return f"tenants/{tenant_id}/tasks/{task_id}/attempts/"


def recording_key(tenant_id: str, task_id: str, attempt_id: str, seq: int) -> str:
    if not _ATTEMPT_ID.fullmatch(attempt_id) or ".." in attempt_id:
        raise NotFound("no such recording")
    if not 0 <= seq < 10**13:
        raise NotFound("no such recording")
    return f"{_attempts_prefix(tenant_id, task_id)}{attempt_id}/live/rec-{seq:013d}.live.webm"


class LiveRecordings:
    """§7's read side. Built per request from the app context."""

    def __init__(self, *, store: Store, objects: Any, db: Any = None) -> None:
        self._store = store
        self._objects = objects
        self._db = db

    def _reader(self) -> Any:
        if self._objects is None:
            raise LiveUnavailable("this deployment has no artifact bucket to read recordings from")
        return self._objects

    def _listing(self, tenant_id: str, task_id: str) -> Any:
        return self._reader().list_objects(_attempts_prefix(tenant_id, task_id),
                                           limit=RECORDING_SCAN_LIMIT)

    def recordings(self, tenant_id: str, task_id: str, *, submitted_by: str | None
                   ) -> dict[str, Any]:
        self._store.get_task(tenant_id, task_id, submitted_by=submitted_by)
        prefix = _attempts_prefix(tenant_id, task_id)
        listing = self._listing(tenant_id, task_id)
        rows = []
        for info in listing.objects:
            if not info.key.startswith(prefix):
                continue
            match = _RECORDING.fullmatch(info.key[len(prefix):])
            if match is None:
                continue
            written = _iso(info.updated)
            rows.append({
                "attempt_id": match.group("a"),
                "seq": int(match.group("seq")),
                "name": info.name,
                "key": info.key,
                "object": info.key,
                "bytes": info.size,
                "created_at": written,
                "started_at": written,
            })
        rows.sort(key=lambda r: (str(r["created_at"] or ""), r["attempt_id"], r["seq"]))
        return {"tenant_id": tenant_id, "task_id": task_id, "recordings": rows,
                "segments": [dict(r) for r in rows], "truncated": bool(listing.truncated)}

    def segment(self, tenant_id: str, task_id: str, attempt_id: str, seq: int, *,
                submitted_by: str | None) -> tuple[Any, int]:
        """The segment's bytes, as an iterator of chunks, and its size. Every
        failure before the first byte is the JSON envelope."""
        self._store.get_task(tenant_id, task_id, submitted_by=submitted_by)
        key = recording_key(tenant_id, task_id, attempt_id, seq)
        reader = self._reader()
        try:
            first = reader.read_range(key, offset=0, length=SEGMENT_CHUNK_BYTES)
        except ObjectAbsent:
            raise NotFound("no such recording (they are kept 7 days)") from None
        except ObjectUnreadable:
            raise LiveUnavailable("the recording could not be read") from None

        def chunks() -> Any:
            yield first.data
            offset = first.end
            while offset < first.total_bytes:
                part = reader.read_range(key, offset=offset, length=SEGMENT_CHUNK_BYTES)
                if not part.data:
                    return
                yield part.data
                offset = part.end

        return chunks(), first.total_bytes

    def actions(self, tenant_id: str, task_id: str, *, submitted_by: str | None,
                viewer: str | None = None) -> dict[str, Any]:
        """The newest attempt's timeline, oldest first: the relay's action log
        (what the agent's CDP proxy forwarded, what the gate refused) merged
        with the task's `live_audit` (what people did, and who). The newest
        attempt is the one either source wrote last.

        LANE LB-V3 (part of archived issue 1030). MEASURED 2026-10-12 on SwarmCloud: after a
        person took control, chose iPhone 15, rotated it and returned control,
        the timeline read "A person took control" and "refused" -- the relay's
        log holds two control lines without a name, and the device and the
        return reached only the audit. The audit is the record of what people
        did (§5.8: written in the transaction that made the change), so it is
        read here, and the relay's own copies of the same take and return are
        dropped (`_DUPLICATED`) rather than shown twice."""
        self._store.get_task(tenant_id, task_id, submitted_by=submitted_by)
        prefix = _attempts_prefix(tenant_id, task_id)
        listing = self._listing(tenant_id, task_id)
        found: list[tuple[str, int, Any]] = []
        for info in listing.objects:
            if not info.key.startswith(prefix):
                continue
            match = _ACTIONS.fullmatch(info.key[len(prefix):])
            if match is not None:
                found.append((match.group("a"), int(match.group("seq")), info))
        audited = self._audited(tenant_id, task_id)
        candidates = [(_moment(_iso(f[2].updated)), f[0]) for f in found]
        candidates += [(_moment(_iso(doc.get("at"))), str(doc["attempt_id"])) for doc in audited
                       if isinstance(doc.get("attempt_id"), str) and doc.get("entry") in _AUDIT_EVENTS]
        if not candidates:
            return {"attempt_id": None, "actions": [], "truncated": bool(listing.truncated)}
        newest = max(candidates, key=lambda c: c[0])[1]
        mine = sorted((f for f in found if f[0] == newest), key=lambda f: f[1])
        budget = MAX_ACTION_BYTES
        kept: list[Any] = []
        for _, _, info in reversed(mine):
            if info.size > budget:
                break
            kept.append(info)
            budget -= info.size
        truncated = bool(listing.truncated) or len(kept) < len(mine)
        lines: list[dict[str, Any]] = []
        for info in reversed(kept):
            data = self._reader().read_range(info.key, offset=0, length=max(info.size, 1)).data
            for raw in data.decode("utf-8", errors="replace").splitlines():
                line = _action_line(raw)
                if line is not None and (line.get("event"), line.get("cause")) not in _DUPLICATED:
                    lines.append(line)
        lines += audit_lines([d for d in audited if d.get("attempt_id") == newest], viewer)
        lines.sort(key=lambda a: (_moment(a["at"]), _EVENT_RANK.get(str(a.get("event")), 1)))
        return {"attempt_id": newest, "actions": lines, "truncated": truncated}

    def _audited(self, tenant_id: str, task_id: str) -> list[dict[str, Any]]:
        """The task's `live_audit` entries in the tenant, in the order they
        were written. A deployment built without Firestore reads none.

        Sorted here, by (`at`, `id`) as `audit_entries` sorts: Firestore
        streams an equality query in document-ID order, and `new_id("la")` is
        random, so the stream's order is not the writing order -- and
        `audit_lines` tells `device_changed` from `rotated` and
        `touch_toggled` by the entry before each one."""
        if self._db is None:
            return []
        query = self._db.collection(LIVE_AUDIT).where(filter=FieldFilter("task_id", "==", task_id))
        rows = [snap.to_dict() or {} for snap in query.stream()]
        rows = [r for r in rows if r.get("tenant_id") == tenant_id]
        rows.sort(key=lambda r: (_moment(_iso(r.get("at"))), str(r.get("id"))))
        return rows


#: The relay's and the gate's lines for a take and a return the audit already
#: records WITH the person's name: the relay's `control_taken` and
#: `control_returned`, the gate's `granted` and its `ended` on the relay's
#: release. The gate's `refused`, and an `ended` the gate caused itself (an
#: insecure page, the page closed), are only in the relay's log and stay.
_DUPLICATED = frozenset({
    ("control_taken", None), ("control_returned", None), ("granted", None),
    ("ended", "released"),
})

#: The order of entries written at the same instant. A Return press that
#: resolves a hand-off writes `handoff_resolved` and `control_returned` in one
#: transaction, at one `now`; the control comes back before the hand-off ends.
_EVENT_RANK: Mapping[str, int] = {
    "handoff_requested": 0,
    "control_returned": 2, "control_ended": 2,
    "handoff_resolved": 3,
}

#: The audit entries the timeline shows, and the event each one is served as.
#: `device_requested` becomes `device_changed`, `rotated` or `touch_toggled`
#: (`audit_lines`). Not shown: viewers joining and leaving, and the session
#: opening and closing -- who watched is the audit's business, not what was done.
_AUDIT_EVENTS = frozenset({
    "control_taken", "control_returned", "control_ended", "control_opened_to_members",
    "control_closed_to_members", "handoff_requested", "handoff_resolved", "device_requested",
})

#: A word the audit's detail may carry to the timeline as `cause` or `outcome`:
#: a fixed name, never free text.
_WORD = re.compile(r"[a-z][a-z0-9_]{0,63}")


def _moment(iso: Any) -> datetime:
    if isinstance(iso, str):
        try:
            at = datetime.fromisoformat(iso)
        except ValueError:
            at = None
        if at is not None:
            return at if at.tzinfo is not None else at.replace(tzinfo=timezone.utc)
    return datetime.min.replace(tzinfo=timezone.utc)


def audit_lines(entries: Sequence[Mapping[str, Any]], viewer: str | None
                ) -> list[dict[str, Any]]:
    """`live_audit` entries, in the order written, as timeline lines.

    Only names reach the console: the entry, the person's address, a cause or
    outcome that is a fixed word, a preset by name, an orientation and a touch
    boolean. Never the detail's other fields (a hand-off's reason, a confirmed
    mismatch's hosts, counts): the audit route serves those to whoever needs
    the whole record."""
    me = (viewer or "").strip().lower()
    out: list[dict[str, Any]] = []
    device: dict[str, Any] | None = None
    for doc in entries:
        entry = doc.get("entry")
        if entry not in _AUDIT_EVENTS or not isinstance(doc.get("at"), (datetime, str)):
            continue
        detail = doc.get("detail") if isinstance(doc.get("detail"), Mapping) else {}
        line: dict[str, Any] = {"at": _iso(doc["at"]), "kind": "control", "event": entry}
        email = doc.get("email")
        if isinstance(email, str) and email:
            line["by"] = email
            line["you"] = bool(me) and email.strip().lower() == me
        for name in ("cause", "outcome"):
            value = detail.get(name)
            if isinstance(value, str) and _WORD.fullmatch(value):
                line[name] = value
        if entry == "device_requested":
            preset = live_preset(detail.get("preset"))
            if preset is None:
                continue
            line["event"], device = _device_step(device, preset["name"], detail)
            line.update({k: v for k, v in device.items() if v is not None})
        out.append(line)
    return out


def _device_step(before: Mapping[str, Any] | None, preset: str, choice: Mapping[str, Any]
                 ) -> tuple[str, dict[str, Any]]:
    """What one device choice changed, against the one before it: the preset
    (`device_changed`), only the orientation (`rotated`) or only the touch
    toggle (`touch_toggled`). An orientation or a toggle the console left out
    is the one before it, on the same preset (`SetDevice`)."""
    orientation = choice.get("orientation") if choice.get("orientation") in (
        "portrait", "landscape") else None
    touch = choice.get("touch") if isinstance(choice.get("touch"), bool) else None
    if before is None or before.get("preset") != preset:
        return "device_changed", {"preset": preset, "orientation": orientation, "touch": touch}
    orientation = orientation or before.get("orientation")
    touch = before.get("touch") if touch is None else touch
    after = {"preset": preset, "orientation": orientation, "touch": touch}
    turned = orientation != before.get("orientation")
    toggled = touch != before.get("touch")
    if turned and not toggled:
        return "rotated", after
    if toggled and not turned:
        return "touch_toggled", after
    return "device_changed", after


def _action_line(raw: str) -> dict[str, Any] | None:
    """One relay line (`{"t": <unix seconds>, ...ACTION_FIELDS}`) as the
    console reads it (`LiveAction`: `at` ISO). A line of any other shape is
    dropped whole, as the relay drops one."""
    try:
        doc = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("t"), (int, float)):
        return None
    if not isinstance(doc.get("kind"), str):
        return None
    out: dict[str, Any] = {
        "at": datetime.fromtimestamp(float(doc["t"]), tz=timezone.utc).isoformat(),
    }
    for name in ACTION_FIELDS:
        value = doc.get(name)
        if value is None:
            continue
        if name == "length":
            if isinstance(value, bool) or not isinstance(value, int):
                return None
        elif not isinstance(value, str):
            return None
        out[name] = value
    return out
