"""Push a local static Space folder directly to Hugging Face Hub via NDJSON commit API.

Uses only Python stdlib. Never prints, logs, or stores the Hugging Face token.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO_ID = "tanvse161507/gemini-web-mcp-bridge"
DEFAULT_SOURCE_DIR = REPO_ROOT / "hf_space"
DEFAULT_BRANCH = "main"
SKIP_NAMES = {"__pycache__", ".git", ".DS_Store", "Thumbs.db"}


def _load_hf_token() -> str:
    env_tok = (os.environ.get("HF_TOKEN") or os.environ.get("HUGGING_FACE_HUB_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    cache_tok_path = Path.home() / ".cache" / "huggingface" / "token"
    if cache_tok_path.is_file():
        tok = cache_tok_path.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    return ""


def _collect_files(source_dir: Path) -> list[tuple[str, Path]]:
    items: list[tuple[str, Path]] = []
    for path in sorted(source_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(source_dir)
        if any(part.startswith(".") or part in SKIP_NAMES for part in rel.parts):
            continue
        items.append((rel.as_posix(), path))
    return items


def push_space_commit(
    *,
    repo_id: str,
    source_dir: Path,
    branch: str,
    summary: str,
    description: str,
    dry_run: bool = False,
) -> int:
    if not source_dir.is_dir():
        print(f"ERROR: source directory not found: {source_dir}", file=sys.stderr)
        return 1

    files = _collect_files(source_dir)
    if not files:
        print(f"ERROR: no files found under {source_dir}", file=sys.stderr)
        return 1

    print(f"Target Space: {repo_id} (branch: {branch})")
    print("Files to upload:", ", ".join(rel for rel, _ in files))
    if dry_run:
        print("Dry run complete — no upload performed.")
        return 0

    token = _load_hf_token()
    if not token:
        print(
            "ERROR: Hugging Face token not found in HF_TOKEN env or ~/.cache/huggingface/token",
            file=sys.stderr,
        )
        return 1

    lines: list[str] = [
        json.dumps(
            {
                "key": "header",
                "value": {
                    "summary": summary,
                    "description": description,
                },
            },
            ensure_ascii=False,
        )
    ]
    for rel, path in files:
        raw = path.read_bytes()
        lines.append(
            json.dumps(
                {
                    "key": "file",
                    "value": {
                        "path": rel,
                        "encoding": "base64",
                        "content": base64.b64encode(raw).decode("ascii"),
                    },
                },
                ensure_ascii=False,
            )
        )

    body = ("\n".join(lines) + "\n").encode("utf-8")
    url = f"https://huggingface.co/api/spaces/{repo_id}/commit/{branch}"
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/x-ndjson",
            "User-Agent": "gemini-web-mcp-bridge-hf-sync/1.0",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            status = resp.status
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")[:400]
        print(f"ERROR: HTTP {exc.code} from Hugging Face API: {err_body}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"ERROR: upload failed: {exc}", file=sys.stderr)
        return 1

    print(f"HTTP {status}")
    print(f"Commit OID: {payload.get('commitOid', '')}")
    print(f"Commit URL: {payload.get('commitUrl', '')}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Push local static files directly to a Hugging Face Space.")
    parser.add_argument("--repo-id", default=DEFAULT_REPO_ID, help="HF Space repo id (owner/name).")
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE_DIR, help="Local directory to upload.")
    parser.add_argument("--branch", default=DEFAULT_BRANCH, help="Target branch (default: main).")
    parser.add_argument("--summary", default="Update Space showcase from GitHub", help="Commit summary.")
    parser.add_argument(
        "--description",
        default="Synced directly from local repository",
        help="Commit description.",
    )
    parser.add_argument("--dry-run", action="store_true", help="List files without uploading.")
    args = parser.parse_args()
    return push_space_commit(
        repo_id=args.repo_id,
        source_dir=args.source_dir.resolve(),
        branch=args.branch,
        summary=args.summary,
        description=args.description,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    raise SystemExit(main())
