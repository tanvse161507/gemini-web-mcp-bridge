import asyncio
import json
import unittest
from typing import Any, Callable, Dict, Optional, Tuple

from gemini2anti.openai_server import (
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


if __name__ == "__main__":
    unittest.main()
