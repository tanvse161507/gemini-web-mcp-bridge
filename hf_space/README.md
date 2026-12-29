---
title: Gemini Web MCP Bridge
emoji: 🌉
colorFrom: blue
colorTo: purple
sdk: static
pinned: true
license: mit
short_description: MCP Server, Offline UI & 0-Token Gemini Web Bridge
tags:
  - mcp
  - mcp-server
  - gemini
  - antigravity
  - ai-agent
  - openai-compatible
---

# gemini-web-mcp-bridge (`v0.5.1`)

MCP Server + offline strict-CSP UI Panel and built-in 0-token OpenAI-compatible bridge (`http://127.0.0.1:8781/v1`) connecting **Google Gemini Web** with **Google Antigravity** (IDE, App & CLI).

### Highlights (`v0.5.1` + latest `main`)
- **Shared Memory Store + Monotonic `rev` + Lazy Delta Pull (`gemini_web_sync_memory`):** Two-way coordination between Gemini Web Panel and Antigravity (`delta` / `full_turn` / `search`), 0 extra Pill characters when synced, ~15–22 token `[WebSync]` signal only for unread Panel turns, echo suppression, and handover/deletion-safe `summary_state` cloning.
- **Second-Brain Runtime Awareness & Antigravity-First Quota Optimization:** Feeds Gemini Web real verified local Antigravity telemetry (Step-0 `<USER_SETTINGS_CHANGE>` & `PLANNER_RESPONSE.model`, `conversation_summaries.db` `RUNNING`/`IDLE` status, exact `input_tokens + cache_read_tokens` + delta context tracking) while recommending lowering Antigravity's host model (`Gemini Helium/Hydrogen Medium`) and keeping full reasoning power on Gemini Web.
- **Compact Pill Mode & 5-Layer Context Anti-Overflow:** Cuts passive Antigravity Pill tokens by ~40–50%, paired with ephemeral tool scratchpads, double-echo suppression, 75% rolling epoch rotation, and shared session memory.
- **Unified 6-Item Add Context Menu:** `Files`, `Folder`, `Mentions`, `Actions`, `Browser`, and `Drive` with strict read-only sandbox & secret redaction.
- **Neon Stream Preflight Guard, 300s Watchdog Diagnostics & 1-Click Auth Recovery:** `>= 45%` safe context threshold, atomic `cursor_offset` + `input_hash` checkpoints, overlap stitching, cookie-cache invalidation, and 1-click Gemini Web re-authentication.
- **HTTP/2 Idle Keepalive & Persisted Mirror Mode:** Non-blocking background idle recycle, 1-click connection refresh, and persisted `Đồng bộ` Host mirror mode.

- **GitHub:** https://github.com/tanvse161507/gemini-web-mcp-bridge
- **Releases & Changelog:** https://github.com/tanvse161507/gemini-web-mcp-bridge/releases
- **Author Portfolio:** https://huggingface.co/spaces/tanvse161507/tuan-anh-nv
- **Companion Space:** https://huggingface.co/spaces/tanvse161507/antigravity-add-model
