import asyncio
import json
from types import SimpleNamespace
import unittest
from typing import Any, Callable, Dict, Optional, Tuple
from unittest.mock import patch

from gemini2anti import client as client_mod
from gemini2anti.openai_server import (
    DEFAULT_SSE_KEEPALIVE_SEC,
    OPENAI_TRANSIENT_MAX_RETRIES,
    TOOL_TAG_CLOSE,
    TOOL_TAG_OPEN,
    OpenAIBridgeServer,
    build_prompt_from_openai_request,
    extract_tool_calls,
    resolve_bridge_model_and_thinking,
)


async def _http_request(
    port: int,
    method: str,
    path: str,
    headers: Optional[Dict[str, str]] = None,
    body: Optional[Dict[str, Any]] = None,
) -> Tuple[int, Dict[str, str], str]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else b""
        hdrs = {"Host": f"127.0.0.1:{port}", "Connection": "close"}
        if body is not None:
            hdrs["Content-Type"] = "application/json"
            hdrs["Content-Length"] = str(len(raw_body))
        if headers:
            hdrs.update(headers)
        req_head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
        writer.write(req_head.encode("ascii") + raw_body)
        await writer.drain()
        raw = await asyncio.wait_for(reader.read(), timeout=10.0)
        head_bytes, body_bytes = raw.split(b"\r\n\r\n", 1)
        lines = head_bytes.decode("iso-8859-1").split("\r\n")
        status = int(lines[0].split(" ")[1])
        resp_hdrs: Dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                resp_hdrs[k.strip().lower()] = v.strip()
        return status, resp_hdrs, body_bytes.decode("utf-8")
    finally:
        writer.close()
        await writer.wait_closed()


class TestOpenAIBridgeServer(unittest.IsolatedAsyncioTestCase):
    async def test_health_models_and_security_headers(self):
        srv = OpenAIBridgeServer(host="127.0.0.1", port=0, strict=True)
        self.assertTrue(await srv.start())
        try:
            status, _, text = await _http_request(srv.actual_port, "GET", "/health")
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(text)["ok"])

            status, _, text = await _http_request(srv.actual_port, "GET", "/v1/models")
            self.assertEqual(status, 200)
            ids = [m["id"] for m in json.loads(text)["data"]]
            self.assertIn("gemini-web-auto", ids)
            self.assertIn("gemini-web-4-high", ids)
            self.assertIn("gemini-web-helium", ids)
            self.assertIn("gemini-web-neon", ids)
            self.assertIn("gemini-web-fast", ids)

            # Reject foreign Host
            status, _, _ = await _http_request(srv.actual_port, "GET", "/health", headers={"Host": "evil.example"})
            self.assertEqual(status, 403)

            # Reject foreign Origin
            status, _, _ = await _http_request(
                srv.actual_port, "GET", "/v1/models", headers={"Origin": "https://evil.example"}
            )
            self.assertEqual(status, 403)
        finally:
            await srv.stop()

    async def test_bearer_token_enforcement(self):
        srv = OpenAIBridgeServer(host="127.0.0.1", port=0, auth_token="secret-xyz", strict=True)
        self.assertTrue(await srv.start())
        try:
            # /health stays readable locally
            s_health, _, _ = await _http_request(srv.actual_port, "GET", "/health")
            self.assertEqual(s_health, 200)

            s_unauth, _, _ = await _http_request(srv.actual_port, "GET", "/v1/models")
            self.assertEqual(s_unauth, 401)

            s_ok, _, _ = await _http_request(
                srv.actual_port,
                "GET",
                "/v1/models",
                headers={"Authorization": "Bearer secret-xyz"},
            )
            self.assertEqual(s_ok, 200)
        finally:
            await srv.stop()

    async def test_non_streaming_chat_with_reasoning_and_tool_calls(self):
        seen: Dict[str, Any] = {}

        async def _fake_runner(
            prompt: str,
            bridge_model: str,
            extended_thinking: bool,
            on_chunk: Callable[[str, Optional[str]], None],
        ) -> Dict[str, Any]:
            seen["prompt"] = prompt
            seen["model"] = bridge_model
            seen["thinking"] = extended_thinking
            payload = (
                "Checking file now.\n"
                f'{TOOL_TAG_OPEN}[{{"name": "read_file", "arguments": {{"path": "README.md"}}}}]{TOOL_TAG_CLOSE}'
            )
            on_chunk(payload, "Let me inspect README.")
            return {"text": payload, "thoughts": "Let me inspect README.", "model": bridge_model}

        srv = OpenAIBridgeServer(host="127.0.0.1", port=0, strict=True, stream_runner=_fake_runner)
        await srv.start()
        try:
            status, _, text = await _http_request(
                srv.actual_port,
                "POST",
                "/v1/chat/completions",
                body={
                    "model": "gemini-web-4-high",
                    "stream": False,
                    "messages": [{"role": "user", "content": "Read README"}],
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": "read_file",
                                "description": "Read a file",
                                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
                            },
                        }
                    ],
                },
            )
            self.assertEqual(status, 200)
            data = json.loads(text)
            choice = data["choices"][0]
            self.assertEqual(choice["finish_reason"], "tool_calls")
            self.assertEqual(choice["message"]["reasoning_content"], "Let me inspect README.")
            self.assertEqual(choice["message"]["content"], "Checking file now.")
            self.assertEqual(len(choice["message"]["tool_calls"]), 1)
            tc = choice["message"]["tool_calls"][0]
            self.assertEqual(tc["function"]["name"], "read_file")
            self.assertEqual(json.loads(tc["function"]["arguments"]), {"path": "README.md"})
            self.assertEqual(seen["model"], "gemini-4")
            self.assertTrue(seen["thinking"])
            self.assertIn("AVAILABLE TOOLS", seen["prompt"])
        finally:
            await srv.stop()

    async def test_streaming_sse_thinking_and_tool_tag_holdback(self):
        async def _fake_stream(
            _prompt: str,
            bridge_model: str,
            _extended_thinking: bool,
            on_chunk: Callable[[str, Optional[str]], None],
        ) -> Dict[str, Any]:
            on_chunk("", "Thinking step 1.")
            await asyncio.sleep(0.01)
            on_chunk("Hello ", "Thinking step 1. Step 2.")
            await asyncio.sleep(0.01)
            # Partial opening tag must be held back until closing tag finishes
            on_chunk("Hello <GEMINI_WEB_TOOL", "Thinking step 1. Step 2.")
            await asyncio.sleep(0.01)
            final = f'Hello {TOOL_TAG_OPEN}[{{"name":"ping","arguments":{{"n":1}}}}]{TOOL_TAG_CLOSE}'
            on_chunk(final, "Thinking step 1. Step 2.")
            return {"text": final, "thoughts": "Thinking step 1. Step 2.", "model": bridge_model}

        srv = OpenAIBridgeServer(host="127.0.0.1", port=0, strict=True, stream_runner=_fake_stream)
        await srv.start()
        try:
            status, hdrs, body = await _http_request(
                srv.actual_port,
                "POST",
                "/v1/chat/completions",
                body={
                    "model": "gemini-web-helium",
                    "stream": True,
                    "messages": [{"role": "user", "content": "Say hello and ping"}],
                },
            )
            self.assertEqual(status, 200)
            self.assertIn("text/event-stream", hdrs.get("content-type", ""))
            self.assertTrue(body.strip().endswith("data: [DONE]"))

            events = []
            for line in body.splitlines():
                if line.startswith("data: ") and line != "data: [DONE]":
                    events.append(json.loads(line[6:]))

            all_reasoning = "".join(e["choices"][0]["delta"].get("reasoning_content", "") for e in events)
            all_content = "".join(e["choices"][0]["delta"].get("content", "") for e in events)
            tool_deltas = [
                tc
                for e in events
                for tc in (e["choices"][0]["delta"].get("tool_calls") or [])
            ]
            self.assertEqual(all_reasoning, "Thinking step 1. Step 2.")
            self.assertEqual(all_content, "Hello ")
            self.assertNotIn("<GEMINI_WEB_TOOL", all_content)
            self.assertEqual(len(tool_deltas), 1)
            self.assertEqual(tool_deltas[0]["function"]["name"], "ping")
            self.assertEqual(events[-1]["choices"][0]["finish_reason"], "tool_calls")
        finally:
            await srv.stop()

    async def test_port_collision_non_strict_graceful(self):
        s1 = OpenAIBridgeServer(host="127.0.0.1", port=0, strict=True)
        self.assertTrue(await s1.start())
        try:
            s2 = OpenAIBridgeServer(host="127.0.0.1", port=s1.actual_port, strict=False)
            started = await s2.start()
            self.assertFalse(started)
            self.assertFalse(s2.running)
        finally:
            await s1.stop()

    def test_helpers(self):
        self.assertEqual(resolve_bridge_model_and_thinking("gemini-web-fast"), ("gemini-helium", False))
        self.assertEqual(resolve_bridge_model_and_thinking("gemini-web-auto", "low"), ("auto", False))
        self.assertEqual(resolve_bridge_model_and_thinking("gemini-web-neon", "max"), ("gemini-neon", True))

        cleaned, calls = extract_tool_calls("plain answer")
        self.assertEqual(cleaned, "plain answer")
        self.assertEqual(calls, [])

        prompt = build_prompt_from_openai_request(
            {
                "messages": [
                    {"role": "system", "content": "Be brief."},
                    {"role": "user", "content": [{"type": "text", "text": "Hi"}]},
                ]
            }
        )
        self.assertIn("[SYSTEM INSTRUCTIONS]", prompt)
        self.assertIn("[USER]\nHi", prompt)
        self.assertGreater(DEFAULT_SSE_KEEPALIVE_SEC, 0)
        self.assertEqual(OPENAI_TRANSIENT_MAX_RETRIES, 2)

    async def test_sse_keepalive_heartbeats_and_disconnect_cancellation(self):
        async def _slow_stream(
            _prompt: str,
            bridge_model: str,
            _extended_thinking: bool,
            on_chunk: Callable[[str, Optional[str]], None],
        ) -> Dict[str, Any]:
            await asyncio.sleep(0.08)
            on_chunk("Final text", None)
            return {"text": "Final text", "thoughts": None, "model": bridge_model}

        srv = OpenAIBridgeServer(
            host="127.0.0.1",
            port=0,
            strict=True,
            stream_runner=_slow_stream,
            sse_keepalive_sec=0.02,
        )
        await srv.start()
        try:
            status, _, body = await _http_request(
                srv.actual_port,
                "POST",
                "/v1/chat/completions",
                body={
                    "model": "gemini-web-auto",
                    "stream": True,
                    "messages": [{"role": "user", "content": "Slow deep reasoning"}],
                },
            )
            self.assertEqual(status, 200)
            self.assertIn(": keep-alive", body)
            self.assertTrue(body.strip().endswith("data: [DONE]"))
            events = [
                json.loads(line[6:])
                for line in body.splitlines()
                if line.startswith("data: ") and line != "data: [DONE]"
            ]
            content = "".join(e["choices"][0]["delta"].get("content", "") for e in events)
            self.assertEqual(content, "Final text")
        finally:
            await srv.stop()

        # Client disconnects mid-heartbeat -> runner_task cancelled cleanly
        cancelled = asyncio.Event()
        started = asyncio.Event()

        async def _hanging_stream(
            _prompt: str,
            _bridge_model: str,
            _extended_thinking: bool,
            _on_chunk: Callable[[str, Optional[str]], None],
        ) -> Dict[str, Any]:
            started.set()
            try:
                await asyncio.sleep(10.0)
            except asyncio.CancelledError:
                cancelled.set()
                raise
            return {"text": "", "thoughts": None, "model": "auto"}

        srv2 = OpenAIBridgeServer(
            host="127.0.0.1",
            port=0,
            strict=True,
            stream_runner=_hanging_stream,
            sse_keepalive_sec=0.02,
        )
        await srv2.start()
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", srv2.actual_port)
            payload = json.dumps(
                {
                    "model": "gemini-web-auto",
                    "stream": True,
                    "messages": [{"role": "user", "content": "Hang"}],
                }
            ).encode("utf-8")
            req = (
                f"POST /v1/chat/completions HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{srv2.actual_port}\r\n"
                f"Content-Type: application/json\r\n"
                f"Content-Length: {len(payload)}\r\n"
                f"Connection: close\r\n\r\n"
            ).encode("ascii") + payload
            writer.write(req)
            await writer.drain()
            await asyncio.wait_for(started.wait(), timeout=2.0)
            await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=2.0)
            writer.close()
            await writer.wait_closed()
            await asyncio.wait_for(cancelled.wait(), timeout=2.0)
            self.assertTrue(cancelled.is_set())
        finally:
            await srv2.stop()

    async def test_default_runner_zero_delta_retry_nonstream_fallback_and_model_fallback(self):
        bridge = client_mod.GeminiWebBridge()
        clients = []
        mode = {"case": "zero_delta_stream_drop"}
        stream_calls = {"n": 0}
        nonstream_calls = {"n": 0}

        class _FakeOpenAIClient:
            def __init__(self):
                self._running = True
                self.account_status = SimpleNamespace(name="AUTHENTICATED")
                self.usage_info = {"tier": {"label": "PRO"}}
                self.quotas = {}
                self.watchdog_timeout = 35.0
                self.closed = False

            async def init(self, timeout: int = 180):
                self._running = True

            async def close(self):
                self.closed = True
                self._running = False

            def list_models(self):
                return [
                    SimpleNamespace(model_name="gemini-argon"),
                    SimpleNamespace(model_name="gemini-neon"),
                    SimpleNamespace(model_name="gemini-helium"),
                ]

            def resolve_model(self, name: str):
                return f"resolved:{name}"

            async def generate_content_stream(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
                stream_calls["n"] += 1
                c = mode["case"]
                if c == "zero_delta_stream_drop":
                    # Emit empty skeleton only, then drop stream before any prose/thought
                    yield SimpleNamespace(text="", thoughts=None, citations=[], images=[])
                    raise ConnectionResetError("dropped before first token")
                if c == "neon_refusal_fallback":
                    if model == "resolved:gemini-neon":
                        yield SimpleNamespace(
                            text="Tôi không được lập trình để làm điều đó.",
                            thoughts=None,
                            citations=[],
                            images=[],
                        )
                        return
                    yield SimpleNamespace(
                        text='Auto answer.\n<ElicitationsGroup message="q"><Elicitation label="x"/></ElicitationsGroup>',
                        thoughts="Thought",
                        citations=[],
                        images=[],
                    )
                    return
                if c == "partial_delta_drop":
                    yield SimpleNamespace(text="Hello ", thoughts=None, citations=[], images=[])
                    await asyncio.sleep(0.01)
                    raise ConnectionResetError("dropped mid-stream after partial text")

            async def generate_content(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
                nonstream_calls["n"] += 1
                # Exceed MODEL_SPECIFIC_TIMEOUT_SEC (0.05s) to prove ttft_sec=None on non-stream fallback
                await asyncio.sleep(0.08)
                return SimpleNamespace(
                    text="Non-stream recovered cleanly",
                    thoughts="Recovered thought",
                    citations=[],
                    images=[],
                )

            async def read_chat(self, cid: str, limit: int = 10):
                return None

        def _factory(*a, **kw):
            c = _FakeOpenAIClient()
            clients.append(c)
            return c

        with (
            patch.object(client_mod, "GeminiClient", side_effect=_factory),
            patch.object(client_mod, "get_gemini_credentials", return_value=("psid", "ts", "cc", "test")),
            patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
            patch.object(client_mod, "MODEL_SPECIFIC_TIMEOUT_SEC", 0.05),
        ):
            srv = OpenAIBridgeServer(bridge_instance=bridge, host="127.0.0.1", port=0, strict=True)
            await srv.start()
            try:
                # 1. Zero-delta stream drop -> recycles client & falls back to non-stream with ttft_sec=None
                status1, _, body1 = await _http_request(
                    srv.actual_port,
                    "POST",
                    "/v1/chat/completions",
                    body={
                        "model": "gemini-web-neon",
                        "stream": True,
                        "messages": [{"role": "user", "content": "Drop before token"}],
                    },
                )
                self.assertEqual(status1, 200)
                events1 = [
                    json.loads(line[6:])
                    for line in body1.splitlines()
                    if line.startswith("data: ") and line != "data: [DONE]"
                ]
                self.assertFalse(any("error" in e for e in events1))
                text1 = "".join(e["choices"][0]["delta"].get("content", "") for e in events1)
                self.assertEqual(text1, "Non-stream recovered cleanly")
                self.assertEqual(stream_calls["n"], 1)
                self.assertEqual(nonstream_calls["n"], 1)
                self.assertEqual(clients[-1].watchdog_timeout, 300.0)

                # 2. Upstream canned refusal on gemini-neon -> marks degraded, falls back to auto, cleans ElicitationsGroup
                mode["case"] = "neon_refusal_fallback"
                status2, _, text2_raw = await _http_request(
                    srv.actual_port,
                    "POST",
                    "/v1/chat/completions",
                    body={
                        "model": "gemini-web-neon",
                        "stream": False,
                        "messages": [{"role": "user", "content": "Refuse on neon"}],
                    },
                )
                self.assertEqual(status2, 200)
                data2 = json.loads(text2_raw)
                self.assertEqual(data2["choices"][0]["message"]["content"], "Auto answer.")
                self.assertNotIn("ElicitationsGroup", data2["choices"][0]["message"]["content"])
                self.assertTrue(bridge.is_model_degraded("gemini-neon"))

                # 3. Partial delta already emitted + mid-stream drop -> MUST NOT splice a second generation!
                mode["case"] = "partial_delta_drop"
                stream_before = stream_calls["n"]
                ns_before = nonstream_calls["n"]
                status3, _, body3 = await _http_request(
                    srv.actual_port,
                    "POST",
                    "/v1/chat/completions",
                    body={
                        "model": "gemini-web-auto",
                        "stream": True,
                        "messages": [{"role": "user", "content": "Partial then drop"}],
                    },
                )
                self.assertEqual(status3, 200)
                self.assertTrue(body3.strip().endswith("data: [DONE]"))
                events3 = [
                    json.loads(line[6:])
                    for line in body3.splitlines()
                    if line.startswith("data: ") and line != "data: [DONE]"
                ]
                prose3 = "".join(
                    e["choices"][0]["delta"].get("content", "")
                    for e in events3
                    if "choices" in e
                )
                self.assertEqual(prose3, "Hello")
                self.assertTrue(any("error" in e for e in events3))
                # Crucial: no retry/non-stream fallback was attempted after partial delta was emitted!
                self.assertEqual(stream_calls["n"], stream_before + 1)
                self.assertEqual(nonstream_calls["n"], ns_before)
            finally:
                await srv.stop()


if __name__ == "__main__":
    unittest.main()
