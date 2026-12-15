#!/usr/bin/env python3
"""mcp-tools.py <kit-profile.yml> [--json]

List the tools of every MCP server in a kit profile, without starting a model.
Works with local (stdio) and remote (streamable HTTP) servers. ${env://NAME}
values are read from the environment, as kit does. Used by "kit-lab tools".
Needs PyYAML: uv run -q --with pyyaml mcp-tools.py <profile.yml>
"""
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request

import yaml

INIT = {"protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "kit-lab-tools", "version": "1"}}


def subst(value):
    """Replace ${env://NAME} like kit does; fail if NAME is not set."""
    if isinstance(value, str):
        def rep(m):
            name = m.group(1)
            if name not in os.environ:
                raise SystemExit(f"environment variable {name} is not set")
            return os.environ[name]
        return re.sub(r"\$\{env://([A-Za-z0-9_]+)\}", rep, value)
    if isinstance(value, list):
        return [subst(v) for v in value]
    if isinstance(value, dict):
        return {k: subst(v) for k, v in value.items()}
    return value


def stdio_tools(cfg):
    env = dict(os.environ, **{k: str(v) for k, v in (cfg.get("environment") or {}).items()})
    p = subprocess.Popen(cfg["command"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, env=env)

    def send(o):
        p.stdin.write(json.dumps(o) + "\n")
        p.stdin.flush()

    def recv(i):
        while True:
            line = p.stdout.readline()
            if not line:
                raise RuntimeError("server exited before answering")
            m = json.loads(line)
            if m.get("id") == i:
                if "error" in m:
                    raise RuntimeError(m["error"].get("message"))
                return m["result"]

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INIT})
        recv_init = recv(1)
        server = recv_init.get("serverInfo", {})
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        tools, cursor, i = [], None, 2
        while True:
            send({"jsonrpc": "2.0", "id": i, "method": "tools/list",
                  "params": {"cursor": cursor} if cursor else {}})
            r = recv(i)
            tools += r.get("tools", [])
            cursor, i = r.get("nextCursor"), i + 1
            if not cursor:
                return server, tools
    finally:
        p.kill()


def http_tools(cfg):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    for h in cfg.get("headers") or []:
        k, _, v = h.partition(":")
        headers[k.strip()] = v.strip()
    url = cfg["url"]

    def post(body):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                sid = r.headers.get("Mcp-Session-Id")
                if sid:
                    headers["Mcp-Session-Id"] = sid
                data = r.read().decode()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:200].strip()}") from None
        if "id" not in body:
            return None
        for line in data.splitlines():          # SSE: "data: {...}", or plain JSON
            line = line[5:].strip() if line.startswith("data:") else line.strip()
            if line.startswith("{"):
                m = json.loads(line)
                if m.get("id") == body["id"]:
                    if "error" in m:
                        raise RuntimeError(m["error"].get("message"))
                    return m["result"]
        raise RuntimeError("no answer in the response")

    server = post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": INIT}).get("serverInfo", {})
    post({"jsonrpc": "2.0", "method": "notifications/initialized"})
    tools, cursor, i = [], None, 2
    while True:
        r = post({"jsonrpc": "2.0", "id": i, "method": "tools/list",
                  "params": {"cursor": cursor} if cursor else {}})
        tools += r.get("tools", [])
        cursor, i = r.get("nextCursor"), i + 1
        if not cursor:
            return server, tools


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    as_json = "--json" in sys.argv
    if not args:
        raise SystemExit(__doc__)
    profile = yaml.safe_load(open(args[0]))
    result, failed = {}, False
    for name, cfg in (profile.get("mcpServers") or {}).items():
        try:
            cfg = subst(cfg)
            kind = cfg.get("type", "local")
            server, tools = (stdio_tools(cfg) if kind == "local" else http_tools(cfg))
            result[name] = {"server": server, "tools": tools}
        except Exception as e:  # report and go on with the next server
            result[name] = {"error": str(e)}
            failed = True
    if as_json:
        print(json.dumps(result, indent=2))
    else:
        for name, r in result.items():
            if "error" in r:
                print(f"\033[1;31m{name}: FAILED\033[0m  {r['error']}")
                continue
            s = r["server"]
            print(f"\033[1;36m{name}\033[0m  {s.get('name', '?')} {s.get('version', '')}  "
                  f"\033[1m{len(r['tools'])} tools\033[0m")
            for t in sorted(r["tools"], key=lambda t: t["name"]):
                desc = ((t.get("description") or "").strip().splitlines() or [""])[0]
                ro = (t.get("annotations") or {}).get("readOnlyHint")
                mark = "  " if ro else "\033[33m* \033[0m" if ro is False else "  "
                print(f"  {mark}{t['name']:<42} {desc[:80]}")
        print("\n\033[33m*\033[0m = the server does not mark the tool as read-only")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
