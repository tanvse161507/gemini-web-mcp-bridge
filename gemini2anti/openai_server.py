"""
Local loopback OpenAI-compatible HTTP/1.1 + SSE server for Google Gemini Web (0-Token Bridge).

Exposes:
  - GET  /health
  - GET  /v1/models (and /models)
  - POST /v1/chat/completions (and /chat/completions) — streaming & non-streaming,
         live `reasoning_content` deltas, and `<GEMINI_WEB_TOOL_CALLS>` -> OpenAI `tool_calls`.

Security & MCP stdio rules:
  - Strictly binds to loopback (`127.0.0.1` by default).
  - Validates `Host` and optional `Origin` headers against loopback hosts (`403` otherwise).
  - Optionally enforces `Authorization: Bearer <GEMINI_WEB_OPENAI_TOKEN>` on `/v1/*` when set.
  - NEVER writes to stdout (MCP stdio uses stdout for JSON-RPC). Logs exclusively via `logging` (stderr).
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import json
import logging
import os
import re
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from gemini2anti.transcript_reader import redact_secrets

logger = logging.getLogger("GeminiWebOpenAI")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("GEMINI_WEB_OPENAI_PORT", "8781") or "8781")
DEFAULT_SSE_KEEPALIVE_SEC: float = float(os.environ.get("GEMINI_WEB_OPENAI_KEEPALIVE_SEC", "15.0") or "15.0")
OPENAI_TRANSIENT_MAX_RETRIES: int = 2
TOOL_TAG_OPEN = "<GEMINI_WEB_TOOL_CALLS>"
TOOL_TAG_CLOSE = "</GEMINI_WEB_TOOL_CALLS>"
_TOOL_TAG_RE = re.compile(
    re.escape(TOOL_TAG_OPEN) + r"\s*(.*?)\s*" + re.escape(TOOL_TAG_CLOSE),
    re.DOTALL,
)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MAX_HEADER_BYTES = 65536
_MAX_BODY_BYTES = 16 * 1024 * 1024

OPENAI_BRIDGE_MODELS: List[Dict[str, Any]] = [
    {
        "id": "gemini-web-auto",
        "name": "Gemini Web · Auto (0-Token)",
        "bridge_model": "auto",
        "thinking": True,
    },
    {
        "id": "gemini-web-4-high",
        "name": "Gemini Web · Gemini 4 High (0-Token)",
        "bridge_model": "gemini-4",
        "thinking": True,
    },
    {
        "id": "gemini-web-helium",
        "name": "Gemini Web · Helium (0-Token)",
        "bridge_model": "gemini-helium",
        "thinking": True,
    },
    {
        "id": "gemini-web-neon",
        "name": "Gemini Web · Neon (0-Token)",
        "bridge_model": "gemini-neon",
        "thinking": True,
    },
    {
        "id": "gemini-web-fast",
        "name": "Gemini Web · Fast Low-Thinking (0-Token)",
        "bridge_model": "gemini-helium",
        "thinking": False,
    },
]
_MODEL_MAP = {m["id"].lower(): m for m in OPENAI_BRIDGE_MODELS}

StreamRunner = Callable[
    [str, str, bool, Callable[[str, Optional[str]], None]],
    Awaitable[Dict[str, Any]],
]


def _normalize_host_header(raw_host: str) -> str:
    value = (raw_host or "").strip().lower()
    if not value:
        return ""
    if value.startswith("["):
        end = value.find("]")
        return value[1:end] if end > 1 else ""
    if ":" in value:
        return value.rsplit(":", 1)[0]
    return value


def is_loopback_host(raw_host: str) -> bool:
    return _normalize_host_header(raw_host) in _LOOPBACK_HOSTS


def is_allowed_origin(raw_origin: str) -> bool:
    if not raw_origin:
        return True
    value = raw_origin.strip()
    if not value or value.lower() == "null":
        return False
    try:
        parsed = urlparse(value)
        hostname = (parsed.hostname or "").lower()
        return parsed.scheme in ("http", "https") and hostname in _LOOPBACK_HOSTS
    except Exception:
        return False


def resolve_bridge_model_and_thinking(
    model_id: str,
    reasoning_effort: Optional[str] = None,
) -> Tuple[str, bool]:
    """Map an OpenAI model ID + optional reasoning_effort to (bridge_model, extended_thinking)."""
    key = (model_id or "").strip().lower()
    entry = _MODEL_MAP.get(key)
    if entry is not None:
        bridge_model = entry["bridge_model"]
        thinking = bool(entry["thinking"])
    elif "neon" in key:
        bridge_model, thinking = "gemini-neon", True
    elif "helium" in key or "flash" in key:
        bridge_model, thinking = "gemini-helium", True
    elif "fast" in key or "lite" in key:
        bridge_model, thinking = "gemini-helium", False
    else:
        bridge_model, thinking = "auto", True

    if isinstance(reasoning_effort, str) and reasoning_effort.strip():
        eff = reasoning_effort.strip().lower()
        if eff in ("none", "off", "low", "minimal"):
            thinking = False
        elif eff in ("medium", "high", "xhigh", "max"):
            thinking = True
    return bridge_model, thinking


def _extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if item.get("type") == "text" and isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item.get("content"), str):
                    parts.append(item["content"])
        return "\n".join(p for p in parts if p)
    if content is None:
        return ""
    return str(content)


def build_prompt_from_openai_request(body: Dict[str, Any]) -> str:
    """Flatten OpenAI chat completions messages + optional tools into a clean prompt."""
    messages = body.get("messages") or []
    sections: List[str] = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = str(msg.get("role") or "user").strip().lower()
        text = _extract_message_text(msg.get("content"))
        if role in ("system", "developer"):
            if text:
                sections.append(f"[SYSTEM INSTRUCTIONS]\n{text}")
        elif role == "user":
            sections.append(f"[USER]\n{text}")
        elif role == "assistant":
            blocks: List[str] = []
            if text:
                blocks.append(text)
            tc_list = msg.get("tool_calls")
            if isinstance(tc_list, list) and tc_list:
                compact_calls = []
                for tc in tc_list:
                    if not isinstance(tc, dict):
                        continue
                    fn = tc.get("function") or {}
                    compact_calls.append(
                        {
                            "id": tc.get("id") or "",
                            "name": fn.get("name") or "",
                            "arguments": fn.get("arguments") or "{}",
                        }
                    )
                if compact_calls:
                    blocks.append(json.dumps(compact_calls, ensure_ascii=False))
            sections.append("[ASSISTANT]\n" + "\n".join(blocks))
        elif role == "tool":
            call_id = str(msg.get("tool_call_id") or "")
            label = f"[TOOL RESULT id={call_id}]" if call_id else "[TOOL RESULT]"
            sections.append(f"{label}\n{text}")
        else:
            sections.append(f"[{role.upper()}]\n{text}")

    tools = body.get("tools")
    tool_choice = body.get("tool_choice")
    if isinstance(tools, list) and tools and tool_choice != "none":
        tool_defs: List[Dict[str, Any]] = []
        for t in tools:
            if not isinstance(t, dict):
                continue
            fn = t.get("function") if t.get("type") == "function" else t
            if isinstance(fn, dict) and fn.get("name"):
                tool_defs.append(
                    {
                        "name": fn["name"],
                        "description": str(fn.get("description") or ""),
                        "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                    }
                )
        if tool_defs:
            schema_json = json.dumps(tool_defs, ensure_ascii=False)
            sections.append(
                "[AVAILABLE TOOLS]\n"
                f"{schema_json}\n\n"
                "When you need to invoke one or more tools, output a single block in this exact format "
                "(you may include a brief explanation before it, and nothing after it):\n"
                f'{TOOL_TAG_OPEN}[{{"name": "<tool_name>", "arguments": {{...}}}}]{TOOL_TAG_CLOSE}\n'
                "Use exact parameter names from the provided JSON schemas. "
                "If no tool call is needed, answer normally without that tag."
            )

    return "\n\n".join(sections).strip()


def extract_tool_calls(text: str) -> Tuple[str, List[Dict[str, Any]]]:
    """Extract `<GEMINI_WEB_TOOL_CALLS>...</GEMINI_WEB_TOOL_CALLS>` blocks into OpenAI tool_calls."""
    raw = text or ""
    if TOOL_TAG_OPEN not in raw:
        return raw, []

    tool_calls: List[Dict[str, Any]] = []
    found_any_block = False

    def _replace(match: re.Match[str]) -> str:
        nonlocal found_any_block
        payload_str = match.group(1).strip()
        try:
            parsed = json.loads(payload_str)
        except Exception:
            return match.group(0)
        items = parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
        parsed_here = False
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            args = item.get("arguments", {})
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    pass
            if not isinstance(args, (dict, list)):
                args = {}
            tool_calls.append(
                {
                    "id": f"call_{uuid.uuid4().hex[:12]}",
                    "type": "function",
                    "function": {
                        "name": name.strip(),
                        "arguments": json.dumps(args, ensure_ascii=False),
                    },
                }
            )
            parsed_here = True
        if parsed_here:
            found_any_block = True
            return ""
        return match.group(0)

    cleaned = _TOOL_TAG_RE.sub(_replace, raw)
    if found_any_block:
        return cleaned.strip(), tool_calls
    return raw, []


def _take_safe_stream_slice(full_text: str, emitted_len: int) -> Tuple[str, int]:
    """
    Emit prose up to any `<GEMINI_WEB_TOOL_CALLS>` marker or partial opening tag suffix.
    Mirrors `takeStreamText` holdback in antigravity-add-model's OpenAI translator.
    """
    end = len(full_text)
    idx = full_text.find(TOOL_TAG_OPEN, emitted_len)
    if idx >= 0:
        end = idx
    else:
        for length in range(len(TOOL_TAG_OPEN) - 1, 0, -1):
            if full_text.endswith(TOOL_TAG_OPEN[:length]):
                candidate_end = len(full_text) - length
                if candidate_end >= emitted_len:
                    end = candidate_end
                break
    if end <= emitted_len:
        return "", emitted_len
    return full_text[emitted_len:end], end


def _models_payload() -> Dict[str, Any]:
    return {
        "object": "list",
        "data": [
            {
                "id": m["id"],
                "object": "model",
                "created": 1767225600,
                "owned_by": "gemini-web-mcp-bridge",
                "display_name": m["name"],
                "context_length": 1048576,
                "max_output_tokens": 65536,
                "supports_reasoning": True,
                "supports_vision": True,
            }
            for m in OPENAI_BRIDGE_MODELS
        ],
    }


def _make_default_runner(bridge_instance: Any) -> StreamRunner:
    from gemini2anti.client import (
        TOTAL_TURN_TIMEOUT_SEC,
        AuthError,
        GeminiTimeoutError,
        ModelInvalidError,
        TemporarilyBlockedError,
        _UpstreamRefusalError,
        _apply_turn_watchdog,
        _clean_model_response_text,
        _is_specific_model,
        _is_upstream_canned_refusal,
        _model_ttft_timeout,
        is_transient_network_error,
    )

    async def _run(
        prompt: str,
        bridge_model: str,
        extended_thinking: bool,
        on_chunk: Callable[[str, Optional[str]], None],
    ) -> Dict[str, Any]:
        is_specific = _is_specific_model(bridge_model)
        effective_model = bridge_model
        if is_specific:
            allowed, _ = bridge_instance.acquire_model_slot(bridge_model)
            if not allowed:
                effective_model = "auto"

        async def _get_client(force_recycle: bool = False) -> Any:
            if force_recycle:
                return await bridge_instance.init_client(force_refresh=True, refresh_cookies=False)
            ensure_fn = getattr(bridge_instance, "ensure_healthy_client", None)
            if callable(ensure_fn):
                return await ensure_fn()
            return await bridge_instance.init_client()

        def _has_emitted() -> bool:
            fn = getattr(on_chunk, "has_emitted", None)
            if callable(fn):
                try:
                    return bool(fn())
                except Exception:
                    return False
            return False

        transient_attempts = 0
        force_nonstream = False
        need_recycle = False

        while True:
            client = await _get_client(force_recycle=need_recycle)
            _apply_turn_watchdog(client, bool(extended_thinking))
            resolved_model = bridge_instance._resolve_model(client, effective_model)
            stream_fn = getattr(client, "generate_content_stream", None)
            s_factory = (
                (lambda: stream_fn(prompt=prompt, model=resolved_model, extended_thinking=extended_thinking))
                if (not force_nonstream and callable(stream_fn))
                else None
            )
            c_factory = lambda: client.generate_content(
                prompt=prompt,
                model=resolved_model,
                extended_thinking=extended_thinking,
            )
            use_ttft = None if force_nonstream else _model_ttft_timeout(effective_model)
            defer_for_refusal = bool(is_specific and effective_model == bridge_model)
            buf_state: Dict[str, Any] = {
                "unlocked": not defer_for_refusal,
                "text": "",
                "thoughts": None,
                "has_buffered": False,
            }

            def _guarded_on_chunk(c_text: str, c_thoughts: Optional[str]) -> None:
                if buf_state["unlocked"]:
                    on_chunk(c_text, c_thoughts)
                    return
                clean_c = _clean_model_response_text(c_text or "")
                buf_state["text"] = c_text or ""
                buf_state["thoughts"] = c_thoughts
                buf_state["has_buffered"] = bool(clean_c or (c_thoughts and str(c_thoughts)))
                if (
                    len(clean_c) > 280
                    or "```" in clean_c
                    or "[[SESSION_TOOL:" in clean_c
                ):
                    buf_state["unlocked"] = True
                    buf_state["has_buffered"] = False
                    on_chunk(c_text, c_thoughts)

            try:
                response = await bridge_instance._run_streaming_or_bounded(
                    client,
                    stream_factory=s_factory,
                    coro_factory=c_factory,
                    ttft_sec=use_ttft,
                    total_sec=TOTAL_TURN_TIMEOUT_SEC,
                    stream_chunk_cb=_guarded_on_chunk,
                )
                if (
                    is_specific
                    and effective_model == bridge_model
                    and _is_upstream_canned_refusal(response)
                ):
                    raise _UpstreamRefusalError(
                        f"Model {effective_model} returned upstream canned refusal"
                    )
                if not buf_state["unlocked"] and buf_state["has_buffered"]:
                    buf_state["unlocked"] = True
                    on_chunk(str(buf_state["text"] or ""), buf_state["thoughts"])
                if is_specific and effective_model == bridge_model:
                    bridge_instance.record_model_success(bridge_model)
                break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if isinstance(exc, (AuthError, TemporarilyBlockedError)):
                    raise
                if _has_emitted():
                    # Partial deltas already streamed to SSE client and salvage failed -> abort cleanly without splicing
                    raise
                if is_transient_network_error(exc) and transient_attempts < OPENAI_TRANSIENT_MAX_RETRIES:
                    transient_attempts += 1
                    need_recycle = True
                    if s_factory is not None:
                        force_nonstream = True
                    continue
                if _is_specific_model(effective_model) and (
                    isinstance(exc, (TimeoutError, GeminiTimeoutError, _UpstreamRefusalError, ModelInvalidError))
                    or is_transient_network_error(exc)
                ):
                    reason = (
                        "upstream_refusal"
                        if isinstance(exc, _UpstreamRefusalError)
                        else (
                            "ttft_timeout"
                            if isinstance(exc, (TimeoutError, GeminiTimeoutError))
                            else "stream_dropped" if is_transient_network_error(exc) else type(exc).__name__.lower()
                        )
                    )
                    bridge_instance.mark_model_degraded(effective_model, reason=reason)
                    effective_model = "auto"
                    transient_attempts = 0
                    force_nonstream = False
                    need_recycle = True
                    continue
                raise

        return {
            "text": _clean_model_response_text(getattr(response, "text", None) or ""),
            "thoughts": getattr(response, "thoughts", None),
            "model": effective_model,
        }

    return _run


class OpenAIBridgeServer:
    """Loopback HTTP/1.1 + SSE server translating OpenAI chat completions to Gemini Web."""

    def __init__(
        self,
        bridge_instance: Any = None,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        auth_token: Optional[str] = None,
        strict: bool = False,
        stream_runner: Optional[StreamRunner] = None,
        sse_keepalive_sec: Optional[float] = None,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.actual_port: int = self.port
        self.auth_token = (
            os.environ.get("GEMINI_WEB_OPENAI_TOKEN", "").strip()
            if auth_token is None
            else auth_token.strip()
        )
        self.strict = strict
        raw_ka = DEFAULT_SSE_KEEPALIVE_SEC if sse_keepalive_sec is None else float(sse_keepalive_sec)
        self.sse_keepalive_sec: float = max(0.01, raw_ka) if raw_ka > 0 else 0.0
        self.running = False
        self._server: Optional[asyncio.AbstractServer] = None
        if stream_runner is not None:
            self._runner = stream_runner
        elif bridge_instance is not None:
            self._runner = _make_default_runner(bridge_instance)
        else:
            from gemini2anti.client import bridge as default_bridge

            self._runner = _make_default_runner(default_bridge)

    async def start(self) -> bool:
        if self.running and self._server is not None:
            return True
        try:
            self._server = await asyncio.start_server(
                self._handle_client,
                host=self.host,
                port=self.port,
            )
            sockets = self._server.sockets or []
            if sockets:
                sockname = sockets[0].getsockname()
                if isinstance(sockname, tuple) and len(sockname) >= 2:
                    self.actual_port = int(sockname[1])
            self.running = True
            logger.info("Gemini Web OpenAI bridge listening on http://%s:%d/v1", self.host, self.actual_port)
            return True
        except OSError as exc:
            if not self.strict and exc.errno in (errno.EADDRINUSE, 10048, 10013):
                logger.info(
                    "OpenAI bridge port %d already in use; skipping duplicate listener.",
                    self.port,
                )
                self.running = False
                return False
            if not self.strict:
                logger.warning("OpenAI bridge failed to start (non-fatal): %s", exc)
                self.running = False
                return False
            raise

    async def stop(self) -> None:
        srv = self._server
        self._server = None
        self.running = False
        if srv is not None:
            srv.close()
            try:
                await asyncio.wait_for(srv.wait_closed(), timeout=3.0)
            except Exception:
                pass

    async def _send_json(
        self,
        writer: asyncio.StreamWriter,
        status_code: int,
        reason: str,
        payload: Dict[str, Any],
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = (
            f"HTTP/1.1 {status_code} {reason}\r\n"
            "Content-Type: application/json; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\n"
            "Cache-Control: no-cache\r\n"
            "Connection: close\r\n"
            "\r\n"
        ).encode("ascii")
        writer.write(headers + body)
        await writer.drain()

    async def _send_sse_headers(self, writer: asyncio.StreamWriter) -> None:
        headers = (
            "HTTP/1.1 200 OK\r\n"
            "Content-Type: text/event-stream; charset=utf-8\r\n"
            "Cache-Control: no-cache\r\n"
            "Connection: close\r\n"
            "X-Accel-Buffering: no\r\n"
            "\r\n"
        ).encode("ascii")
        writer.write(headers)
        await writer.drain()

    async def _write_sse_json(self, writer: asyncio.StreamWriter, payload: Dict[str, Any]) -> None:
        chunk = f"data: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
        writer.write(chunk)
        await writer.drain()

    async def _read_http_request(
        self,
        reader: asyncio.StreamReader,
    ) -> Optional[Tuple[str, str, Dict[str, str], bytes]]:
        raw_head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=15.0)
        if len(raw_head) > _MAX_HEADER_BYTES:
            raise ValueError("HTTP headers too large")
        lines = raw_head.decode("iso-8859-1").split("\r\n")
        if not lines or not lines[0]:
            return None
        parts = lines[0].split(" ")
        if len(parts) < 2:
            return None
        method = parts[0].upper()
        target = parts[1].split("?", 1)[0]
        headers: Dict[str, str] = {}
        for line in lines[1:]:
            if not line or ":" not in line:
                continue
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()

        content_len = 0
        if "content-length" in headers:
            content_len = int(headers["content-length"])
            if content_len < 0 or content_len > _MAX_BODY_BYTES:
                raise ValueError("Request body too large")
        body = await asyncio.wait_for(reader.readexactly(content_len), timeout=30.0) if content_len > 0 else b""
        return method, target, headers, body

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            req = await self._read_http_request(reader)
            if req is None:
                return
            method, path, headers, raw_body = req

            host_hdr = headers.get("host", "")
            if not host_hdr or not is_loopback_host(host_hdr):
                await self._send_json(
                    writer,
                    403,
                    "Forbidden",
                    {"error": {"message": "Loopback Host header required.", "type": "forbidden"}},
                )
                return

            origin_hdr = headers.get("origin", "")
            if origin_hdr and not is_allowed_origin(origin_hdr):
                await self._send_json(
                    writer,
                    403,
                    "Forbidden",
                    {"error": {"message": "Foreign Origin header rejected.", "type": "forbidden"}},
                )
                return

            if method == "OPTIONS":
                writer.write(
                    b"HTTP/1.1 204 No Content\r\n"
                    b"Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n"
                    b"Access-Control-Allow-Headers: Content-Type, Authorization\r\n"
                    b"Connection: close\r\n\r\n"
                )
                await writer.drain()
                return

            if path == "/health" and method == "GET":
                await self._send_json(
                    writer,
                    200,
                    "OK",
                    {
                        "ok": True,
                        "status": "ok",
                        "service": "gemini-web-openai-bridge",
                        "port": self.actual_port,
                    },
                )
                return

            if self.auth_token and path.startswith(("/v1/", "/models", "/chat/")):
                auth = headers.get("authorization", "")
                if auth != f"Bearer {self.auth_token}":
                    await self._send_json(
                        writer,
                        401,
                        "Unauthorized",
                        {"error": {"message": "Invalid or missing bearer token.", "type": "auth_error"}},
                    )
                    return

            if method == "GET" and path in ("/v1/models", "/models"):
                await self._send_json(writer, 200, "OK", _models_payload())
                return

            if method == "POST" and path in ("/v1/chat/completions", "/chat/completions"):
                await self._handle_chat_completions(writer, raw_body)
                return

            await self._send_json(
                writer,
                404,
                "Not Found",
                {"error": {"message": f"Unknown route: {method} {path}", "type": "not_found"}},
            )
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError):
            pass
        except Exception as exc:
            safe_err = redact_secrets(str(exc))
            logger.debug("OpenAI bridge request error: %s", safe_err)
            try:
                await self._send_json(
                    writer,
                    500,
                    "Internal Server Error",
                    {"error": {"message": safe_err, "type": "server_error"}},
                )
            except Exception:
                pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def _handle_chat_completions(self, writer: asyncio.StreamWriter, raw_body: bytes) -> None:
        try:
            body = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except Exception:
            await self._send_json(
                writer,
                400,
                "Bad Request",
                {"error": {"message": "Invalid JSON body.", "type": "invalid_request_error"}},
            )
            return

        if not isinstance(body, dict):
            await self._send_json(
                writer,
                400,
                "Bad Request",
                {"error": {"message": "Request body must be a JSON object.", "type": "invalid_request_error"}},
            )
            return

        model_id = str(body.get("model") or "gemini-web-auto")
        reasoning_effort = body.get("reasoning_effort")
        if not reasoning_effort and isinstance(body.get("reasoning"), dict):
            reasoning_effort = body["reasoning"].get("effort")
        bridge_model, extended_thinking = resolve_bridge_model_and_thinking(
            model_id,
            reasoning_effort=str(reasoning_effort) if reasoning_effort is not None else None,
        )
        prompt = build_prompt_from_openai_request(body)
        if not prompt:
            await self._send_json(
                writer,
                400,
                "Bad Request",
                {"error": {"message": "Empty messages payload.", "type": "invalid_request_error"}},
            )
            return

        stream = bool(body.get("stream"))
        completion_id = f"chatcmpl-{uuid.uuid4().hex[:16]}"
        created = int(time.time())

        if not stream:
            try:
                result = await self._runner(prompt, bridge_model, extended_thinking, lambda _t, _th: None)
            except Exception as exc:
                safe_err = redact_secrets(str(exc))
                await self._send_json(
                    writer,
                    502,
                    "Bad Gateway",
                    {"error": {"message": safe_err, "type": "upstream_error"}},
                )
                return
            full_text = str(result.get("text") or "")
            thoughts = result.get("thoughts")
            clean_text, tool_calls = extract_tool_calls(full_text)
            msg_obj: Dict[str, Any] = {
                "role": "assistant",
                "content": clean_text if (clean_text or not tool_calls) else None,
            }
            if thoughts:
                msg_obj["reasoning_content"] = str(thoughts)
            if tool_calls:
                msg_obj["tool_calls"] = tool_calls
            payload = {
                "id": completion_id,
                "object": "chat.completion",
                "created": created,
                "model": model_id,
                "choices": [
                    {
                        "index": 0,
                        "message": msg_obj,
                        "finish_reason": "tool_calls" if tool_calls else "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                },
            }
            await self._send_json(writer, 200, "OK", payload)
            return

        # Streaming SSE mode
        try:
            await self._send_sse_headers(writer)
        except (ConnectionResetError, BrokenPipeError, OSError):
            return

        queue: asyncio.Queue[Optional[Tuple[str, Optional[str]]]] = asyncio.Queue()
        emitted_text_len = 0
        emitted_thought_len = 0
        emitted_text_prefix = ""
        queued_state = {"has_emitted": False}
        last_full_text = ""
        sent_role = False

        def _on_chunk(c_text: str, c_thoughts: Optional[str]) -> None:
            if c_thoughts and str(c_thoughts):
                queued_state["has_emitted"] = True
            if c_text:
                prose_preview, _ = _take_safe_stream_slice(str(c_text), 0)
                if prose_preview:
                    queued_state["has_emitted"] = True
            queue.put_nowait((c_text, c_thoughts))

        _on_chunk.has_emitted = lambda: bool(  # type: ignore[attr-defined]
            queued_state["has_emitted"] or emitted_text_len > 0 or emitted_thought_len > 0
        )

        runner_task = asyncio.create_task(self._runner(prompt, bridge_model, extended_thinking, _on_chunk))
        runner_task.add_done_callback(lambda _t: queue.put_nowait(None))

        try:
            while True:
                if self.sse_keepalive_sec > 0:
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=self.sse_keepalive_sec)
                    except asyncio.TimeoutError:
                        if runner_task.done():
                            if queue.empty():
                                break
                            continue
                        try:
                            writer.write(b": keep-alive\n\n")
                            await writer.drain()
                        except (ConnectionResetError, BrokenPipeError, OSError):
                            return
                        continue
                else:
                    item = await queue.get()

                if item is None:
                    break
                cur_text, cur_thoughts = item
                last_full_text = cur_text or last_full_text

                if cur_thoughts:
                    th_str = str(cur_thoughts)
                    if len(th_str) > emitted_thought_len:
                        th_delta = th_str[emitted_thought_len:]
                        emitted_thought_len = len(th_str)
                        delta_obj: Dict[str, Any] = {"reasoning_content": th_delta}
                        if not sent_role:
                            delta_obj["role"] = "assistant"
                            sent_role = True
                        await self._write_sse_json(
                            writer,
                            {
                                "id": completion_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": model_id,
                                "choices": [{"index": 0, "delta": delta_obj, "finish_reason": None}],
                            },
                        )

                if cur_text:
                    if emitted_text_len > 0 and not cur_text.startswith(emitted_text_prefix):
                        pass
                    else:
                        prose_slice, emitted_text_len = _take_safe_stream_slice(cur_text, emitted_text_len)
                        if prose_slice:
                            emitted_text_prefix = cur_text[:emitted_text_len]
                            delta_obj = {"content": prose_slice}
                            if not sent_role:
                                delta_obj["role"] = "assistant"
                                sent_role = True
                            await self._write_sse_json(
                                writer,
                                {
                                    "id": completion_id,
                                    "object": "chat.completion.chunk",
                                    "created": created,
                                    "model": model_id,
                                    "choices": [{"index": 0, "delta": delta_obj, "finish_reason": None}],
                                },
                            )

            try:
                result = await runner_task
            except Exception as exc:
                safe_err = redact_secrets(str(exc))
                await self._write_sse_json(
                    writer,
                    {"error": {"message": safe_err, "type": "upstream_error"}},
                )
                writer.write(b"data: [DONE]\n\n")
                await writer.drain()
                return

            final_text = str(result.get("text") or last_full_text or "")
            final_thoughts = str(result.get("thoughts") or "")
            if len(final_thoughts) > emitted_thought_len:
                delta_th: Dict[str, Any] = {"reasoning_content": final_thoughts[emitted_thought_len:]}
                if not sent_role:
                    delta_th["role"] = "assistant"
                    sent_role = True
                await self._write_sse_json(
                    writer,
                    {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model_id,
                        "choices": [
                            {
                                "index": 0,
                                "delta": delta_th,
                                "finish_reason": None,
                            }
                        ],
                    },
                )

            if emitted_text_len > 0 and not final_text.startswith(emitted_text_prefix):
                remainder = ""
            else:
                remainder = final_text[emitted_text_len:]
            clean_rem, tool_calls = extract_tool_calls(remainder)
            if clean_rem:
                delta_rem: Dict[str, Any] = {"content": clean_rem}
                if not sent_role:
                    delta_rem["role"] = "assistant"
                    sent_role = True
                await self._write_sse_json(
                    writer,
                    {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model_id,
                        "choices": [{"index": 0, "delta": delta_rem, "finish_reason": None}],
                    },
                )

            if tool_calls:
                streamed_calls = [
                    {
                        "index": idx,
                        "id": tc["id"],
                        "type": "function",
                        "function": tc["function"],
                    }
                    for idx, tc in enumerate(tool_calls)
                ]
                delta_tc: Dict[str, Any] = {"tool_calls": streamed_calls}
                if not sent_role:
                    delta_tc["role"] = "assistant"
                    sent_role = True
                await self._write_sse_json(
                    writer,
                    {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": model_id,
                        "choices": [{"index": 0, "delta": delta_tc, "finish_reason": None}],
                    },
                )
                finish_reason = "tool_calls"
            else:
                finish_reason = "stop"

            final_delta: Dict[str, Any] = {}
            if not sent_role:
                final_delta["role"] = "assistant"
                sent_role = True
            await self._write_sse_json(
                writer,
                {
                    "id": completion_id,
                    "object": "chat.completion.chunk",
                    "created": created,
                    "model": model_id,
                    "choices": [{"index": 0, "delta": final_delta, "finish_reason": finish_reason}],
                },
            )
            writer.write(b"data: [DONE]\n\n")
            await writer.drain()
        except (ConnectionResetError, BrokenPipeError, OSError):
            return
        finally:
            if not runner_task.done():
                runner_task.cancel()
                await asyncio.gather(runner_task, return_exceptions=True)


async def _serve_forever(host: str, port: int) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    server = OpenAIBridgeServer(host=host, port=port, strict=True)
    await server.start()
    try:
        while server.running:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await server.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Gemini Web OpenAI-compatible 0-Token Bridge")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Loopback bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Bind port (default: 8781)")
    args = parser.parse_args()
    asyncio.run(_serve_forever(args.host, args.port))


if __name__ == "__main__":
    main()
