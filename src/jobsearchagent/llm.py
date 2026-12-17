"""Generative Ollama client used by writers and apply reasoning."""

from __future__ import annotations

import sys
import time
from collections.abc import Mapping, Sequence
from typing import Any

import httpx

from .config import get_settings


Message = Mapping[str, Any]
OutputFormat = str | Mapping[str, Any]
_LOAD_ATTEMPTS = 3
_LOAD_TIMEOUT_MARK = "timed out waiting for llama-server"


def chat(
    messages: Sequence[Message],
    model: str | None = None,
    format: OutputFormat | None = None,
    *,
    timeout: float | None = None,
    client: httpx.Client | None = None,
) -> str:
    """Generate one non-streaming Ollama chat response.

    ``model=None`` or ``model="writer"`` selects ``WRITER_MODEL``.
    ``model="apply"`` selects ``APPLY_MODEL``. A concrete Ollama model name
    can also be passed directly.

    When ``timeout`` is omitted, ``WRITER_TIMEOUT_SECONDS`` is used (default 900).
    """

    if not messages:
        raise ValueError("At least one chat message is required")

    settings = get_settings()
    selected_model = {
        None: settings.writer_model,
        "writer": settings.writer_model,
        "apply": settings.apply_model,
    }.get(model, model)
    request_timeout = (
        timeout if timeout is not None else settings.writer_timeout_seconds
    )

    payload: dict[str, Any] = {
        "model": selected_model,
        "messages": [dict(message) for message in messages],
        "stream": False,
        "keep_alive": "30m",
        "options": {"num_ctx": settings.writer_num_ctx},
    }
    if format is not None:
        payload["format"] = format

    owns_client = client is None
    http_client = client or httpx.Client(timeout=request_timeout)
    try:
        body = _post_chat(
            http_client,
            f"{settings.ollama_base_url.rstrip('/')}/api/chat",
            payload,
            model=str(selected_model),
        )
    finally:
        if owns_client:
            http_client.close()

    message = body.get("message")
    if not isinstance(message, dict) or not isinstance(message.get("content"), str):
        raise ValueError("Ollama response has no string 'message.content'")
    content = message["content"]
    if body.get("done_reason") == "length":
        raise ValueError(
            "Ollama truncated the reply (context window full). "
            "Increase WRITER_NUM_CTX in .env and retry."
        )
    return content


def _post_chat(
    client: httpx.Client,
    url: str,
    payload: dict[str, Any],
    *,
    model: str,
) -> dict[str, Any]:
    """POST one chat, retrying when a cold CPU load exceeds Ollama's limit."""

    last_detail = ""
    for attempt in range(1, _LOAD_ATTEMPTS + 1):
        response = client.post(url, json=payload)
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            last_detail = _http_detail(exc)
            if attempt < _LOAD_ATTEMPTS and _model_load_timed_out(last_detail):
                print(
                    f"Ollama stopped waiting for {model} to finish loading "
                    f"(attempt {attempt}/{_LOAD_ATTEMPTS}). Retrying.",
                    file=sys.stderr,
                    flush=True,
                )
                time.sleep(2)
                continue
            raise RuntimeError(_explain_http_error(model, last_detail)) from exc
        body = response.json()
        if not isinstance(body, dict):
            raise ValueError("Ollama response was not a JSON object")
        return body
    raise RuntimeError(_explain_http_error(model, last_detail))


def _http_detail(exc: httpx.HTTPStatusError) -> str:
    response = exc.response
    body = (response.text or "").strip().replace("\n", " ")
    if len(body) > 400:
        body = body[:397] + "..."
    detail = body or response.reason_phrase or "no response body"
    return f"HTTP {response.status_code} from {response.request.url}: {detail}"


def _model_load_timed_out(detail: str) -> bool:
    return _LOAD_TIMEOUT_MARK in detail.casefold()


def _explain_http_error(model: str, detail: str) -> str:
    message = f"Ollama error for {model}: {detail}"
    if _model_load_timed_out(detail):
        message += (
            "\nThe writer model was still loading when Ollama's 5-minute limit "
            "ran out. On this CPU that first load often needs longer. Quit Ollama "
            "from the menu bar, then run:\n"
            "  launchctl setenv OLLAMA_LOAD_TIMEOUT 15m\n"
            "Open Ollama again and rerun this command."
        )
    return message
