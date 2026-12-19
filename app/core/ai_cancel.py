"""User-scoped in-memory cancellation registry for in-flight AI requests."""

import re
import threading

_VALID_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_LOCK = threading.Lock()
_REGISTRY: dict[tuple[int, str], threading.Event] = {}


def _is_valid_request_id(request_id: object) -> bool:
    return isinstance(request_id, str) and bool(_VALID_REQUEST_ID_RE.match(request_id))


def register_request(user_id: int, request_id: str) -> threading.Event:
    """Register an in-flight AI request for (user_id, request_id) and return its cancel Event."""
    event = threading.Event()
    if not _is_valid_request_id(request_id):
        return event
    with _LOCK:
        _REGISTRY[(int(user_id), request_id)] = event
    return event


def cancel_request(user_id: int, request_id: str) -> bool:
    """Signal cancellation for an active request belonging to user_id."""
    if not _is_valid_request_id(request_id):
        return False
    with _LOCK:
        event = _REGISTRY.get((int(user_id), request_id))
        if event is None:
            return False
        event.set()
        return True


def unregister_request(user_id: int, request_id: str) -> None:
    """Remove a completed or aborted request from the registry."""
    if not _is_valid_request_id(request_id):
        return
    with _LOCK:
        _REGISTRY.pop((int(user_id), request_id), None)
