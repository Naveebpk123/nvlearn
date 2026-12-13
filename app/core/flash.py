"""Session-backed flash messages and JSON X-Flash-Messages header helpers."""

import json
from typing import List, Tuple, Union

from fastapi import Request, Response


def flash(request: Request, message: str, category: str = "success") -> None:
    """Queue a flash notification in the user's Starlette session."""
    if "session" not in request.scope:
        return
    flashes = list(request.session.get("_flashes") or [])
    flashes.append([str(category), str(message)])
    request.session["_flashes"] = flashes


def get_flashed_messages(
    request: Request, with_categories: bool = True
) -> Union[List[Tuple[str, str]], List[str]]:
    """Pop and return queued flash messages from the Starlette session."""
    if "session" not in request.scope:
        return []
    raw = request.session.pop("_flashes", []) or []
    if with_categories:
        return [(str(item[0]), str(item[1])) for item in raw if len(item) >= 2]
    return [str(item[1]) for item in raw if len(item) >= 2]


def is_fetch_or_json_request(
    request: Request, response: Response | None = None
) -> bool:
    """Return True when the client is performing a fetch/JSON request rather than HTML navigation."""
    x_requested = (request.headers.get("x-requested-with") or "").lower()
    if x_requested == "fetch" or x_requested == "xmlhttprequest":
        return True
    accept = (request.headers.get("accept") or "").lower()
    if "application/json" in accept and "text/html" not in accept:
        return True
    if response is not None:
        ct = (response.headers.get("content-type") or "").lower()
        if "application/json" in ct:
            return True
    return False
