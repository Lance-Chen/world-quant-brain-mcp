#!/usr/bin/env python3
"""Start the local MCP server temporarily and verify its public HTTP contract."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "mcp-interface-v1.json"


def expected_tool_count() -> int:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    return len(contract["tools"])


def wait_for_health(url: str, timeout: float) -> dict:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # server may still be starting
            last_error = exc
        time.sleep(0.5)
    raise RuntimeError(f"health endpoint did not become ready: {last_error}")


def tool_text(result: object) -> str:
    content = getattr(result, "content", [])
    return "\n".join(str(getattr(item, "text", "")) for item in content)


async def inspect_mcp(url: str) -> tuple[int, bool, bool]:
    async with streamablehttp_client(url) as (read, write, _):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            capability = await session.call_tool("get_server_capabilities", {})
            blocked_submit = await session.call_tool(
                "submit_alpha",
                {
                    "alpha_id": "deploymentSmokeAlpha",
                    "user_confirmation": "SUBMIT deploymentSmokeAlpha",
                },
            )
            submit_was_blocked = (
                not blocked_submit.isError
                and "SUBMISSION_DISABLED" in tool_text(blocked_submit)
            )
            return len(tools.tools), bool(capability.isError), submit_was_blocked


def verify(base_url: str, mcp_url: str, timeout: float) -> dict:
    health = wait_for_health(f"{base_url}/health", timeout)
    tool_count, capability_error, submit_was_blocked = asyncio.run(
        inspect_mcp(mcp_url)
    )
    if health.get("status") != "healthy":
        raise RuntimeError(f"unexpected health response: {health}")
    expected_tools = expected_tool_count()
    if tool_count != expected_tools:
        raise RuntimeError(f"expected {expected_tools} MCP tools, got {tool_count}")
    if capability_error:
        raise RuntimeError("get_server_capabilities returned an MCP error")
    if not submit_was_blocked:
        raise RuntimeError("submit_alpha was not blocked while submission was disabled")
    return {
        "health": health,
        "tool_count": tool_count,
        "submit_disabled_gate": "PASS",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8899)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument(
        "--url",
        help="Verify an already running MCP endpoint instead of starting a local server",
    )
    args = parser.parse_args()

    if args.url:
        mcp_url = args.url.rstrip("/")
        base_url = mcp_url.removesuffix("/mcp")
        print(json.dumps(verify(base_url, mcp_url, args.timeout), ensure_ascii=False))
        return 0

    env = os.environ.copy()
    env.update(
        {
            "MCP_HOST": args.host,
            "MCP_PORT": str(args.port),
            "BRAIN_ENABLE_SUBMIT_ALPHA": "false",
            "REDIS_HOST": "127.0.0.1",
            "REDIS_PORT": "6399",
        }
    )
    base_url = f"http://{args.host}:{args.port}"

    with tempfile.TemporaryDirectory(
        prefix="brain-mcp-smoke-", ignore_cleanup_errors=True
    ) as temp_dir:
        stdout_path = Path(temp_dir) / "stdout.log"
        stderr_path = Path(temp_dir) / "stderr.log"
        with stdout_path.open("w", encoding="utf-8") as stdout, stderr_path.open(
            "w", encoding="utf-8"
        ) as stderr:
            process = subprocess.Popen(
                [sys.executable, "main.py"],
                cwd=ROOT,
                env=env,
                stdout=stdout,
                stderr=stderr,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

        try:
            print(
                json.dumps(
                    verify(base_url, f"{base_url}/mcp", args.timeout),
                    ensure_ascii=False,
                )
            )
            return 0
        except Exception:
            if process.poll() is not None:
                print(stderr_path.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                # Windows can release redirected file handles shortly after wait().
                time.sleep(0.5)


if __name__ == "__main__":
    raise SystemExit(main())
