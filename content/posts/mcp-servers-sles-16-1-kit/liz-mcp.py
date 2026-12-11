#!/usr/bin/env python3
"""liz-mcp: a stdio MCP server that forwards questions to Rancher's AI assistant (Liz).

Environment: RANCHER_URL (https://rancher.example.com) and RANCHER_TOKEN (an API token of a user
with the "Liz User" global role). Liz then acts with that user's Rancher permissions.

Tools:
  list_liz_agents             which Liz agents this user can use
  ask_liz(prompt, chat_id?, agent?)
                              send a request; returns the chat_id and Liz's answer. If Liz wants to
                              change something it pauses and asks for confirmation.
  confirm_liz(chat_id, approve)
                              answer a pending confirmation ("yes" applies it, anything else cancels)
Debug: LIZ_MCP_RAW=/path/file appends every raw WebSocket frame to that file.
"""
import json, os, re, sys
import websocket  # python313-websocket-client

PROXY = "/api/v1/namespaces/cattle-ai-agent-system/services/http:rancher-ai-agent:80/proxy/v1/ws/messages"
RAW = os.environ.get("LIZ_MCP_RAW")


def _url(chat_id=None):
    base = os.environ["RANCHER_URL"].rstrip("/")
    base = base.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
    return base + PROXY + (f"/{chat_id}" if chat_id else "")


def _connect(chat_id=None):
    ws = websocket.create_connection(_url(chat_id), timeout=600,
                                     header=[f"Cookie: R_SESS={os.environ['RANCHER_TOKEN']}"])
    meta = ws.recv()
    _raw(meta)
    m = re.search(r"<chat-metadata>(.*?)</chat-metadata>", meta, re.S)
    return ws, (json.loads(m.group(1)) if m else {})


def _raw(frame):
    if RAW:
        with open(RAW, "a") as f:
            f.write(frame + "\n")


def _plan_summary(raw_json):
    """Short, readable version of Liz's <confirmation-response> plan."""
    try:
        items = json.loads(raw_json)
    except Exception:
        return raw_json[:500]
    lines = []
    for it in items if isinstance(items, list) else [items]:
        r = it.get("resource", {})
        where = f"{r.get('kind', '?')} {r.get('namespace', '')}/{r.get('name', '?')} on cluster {r.get('cluster', '?')}"
        p = it.get("payload", {})
        lines.append(f"- {it.get('type', 'change')}: {where}")
        for op in (p.get("patch") or []) if isinstance(p, dict) else []:
            lines.append(f"    {op.get('op')} {op.get('path')} = {json.dumps(op.get('value'))[:120]}")
        if it.get("type") == "create" and isinstance(p, dict):
            spec = p.get("spec", {})
            extra = {k: spec[k] for k in ("replicas",) if k in spec}
            imgs = [c.get("image") for c in spec.get("template", {}).get("spec", {}).get("containers", [])]
            lines.append(f"    {json.dumps(extra)} images={imgs}" if extra or imgs else "")
    return "\n".join(l for l in lines if l)


def _clean(buf):
    """Turn Liz's tagged stream into plain text plus flags."""
    errors = re.findall(r"<(?:error|chat-error|auth-error)>(.*?)</(?:error|chat-error|auth-error)>", buf, re.S)
    confirm = re.search(r"<confirmation-response>(.*?)</confirmation-response>", buf, re.S)
    buf = re.sub(r"<confirmation-response>.*?</confirmation-response>", "", buf, flags=re.S)
    agents = list(dict.fromkeys(re.findall(r'<processing-subagent-start>\{"name": "([^"]+)"', buf)))
    text = re.sub(r"<(mcp-response|processing-subagent-start|processing-subagent-end)>.*?</\1>", "", buf, flags=re.S)
    text = re.sub(r"<(error|chat-error|auth-error|agent-metadata|chat-metadata)>.*?</\1>", "", text, flags=re.S)
    text = re.sub(r"</?[a-z][a-z0-9-]*(?: [^>]*)?>", "", text)
    text = text.strip()
    if agents:
        text = f"(answered by Liz agent: {', '.join(agents)})\n\n" + text
    return text, errors, confirm


def _talk(prompt, chat_id=None, agent=""):
    ws, meta = _connect(chat_id)
    chat_id = meta.get("chatId", chat_id)
    req = {"prompt": prompt}
    if agent:
        req["agent"] = agent
    ws.send(json.dumps(req))
    buf = ""
    while True:
        frame = ws.recv()
        _raw(frame)
        buf += frame
        if buf.rstrip().endswith("</message>") or re.search(r"</(error|chat-error|auth-error)>\s*$", buf):
            break
    ws.close()
    text, errors, confirm = _clean(buf)
    out = f"chat_id: {chat_id}\n\n{text}"
    if errors:
        out += "\n\nLiz error: " + " | ".join(e.strip() for e in errors)
    if confirm:
        out += ("\n\nLiz is waiting for confirmation of this plan:\n" + _plan_summary(confirm.group(1)) +
                "\nShow the user this plan. After the user decides, call confirm_liz with this chat_id.")
    return out, bool(errors)


def list_agents(_args):
    ws, meta = _connect()
    ws.close()
    rows = [f"- {a.get('name')}: {a.get('displayName') or ''} ({a.get('status', '')})".rstrip()
            for a in meta.get("agents", [])]
    return "\n".join(rows) or "No Liz agents are available to this user.", False


def ask(args):
    return _talk(args["prompt"], args.get("chat_id") or None, args.get("agent") or "")


def confirm(args):
    return _talk("yes" if args.get("approve") else "no", args["chat_id"])


TOOLS = {
    "list_liz_agents": (list_agents, "List the Liz agents (Rancher, Fleet, virtualization, ...) this user can use.",
                        {"type": "object", "properties": {}}),
    "ask_liz": (ask, "Ask Rancher's AI assistant (Liz) a question or give it a task. Liz uses its own agents and "
                     "acts with the Rancher permissions of the configured token. Returns a chat_id; pass it back "
                     "to continue the same conversation.",
                {"type": "object", "required": ["prompt"], "properties": {
                    "prompt": {"type": "string", "description": "The request for Liz, in plain language."},
                    "chat_id": {"type": "string", "description": "Continue this Liz chat (optional)."},
                    "agent": {"type": "string", "description": "Send to one Liz agent by name (optional)."}}}),
    "confirm_liz": (confirm, "Answer a pending Liz confirmation. Only call this after the user has approved or "
                             "rejected the change Liz proposed.",
                    {"type": "object", "required": ["chat_id", "approve"], "properties": {
                        "chat_id": {"type": "string"},
                        "approve": {"type": "boolean", "description": "true applies the change, false cancels it."}}}),
}
VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]


def reply(i, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": i}
    msg.update({"error": error} if error else {"result": result})
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    if not line.strip():
        continue
    req = json.loads(line)
    method, i, params = req.get("method"), req.get("id"), req.get("params") or {}
    if i is None:  # notification
        continue
    if method == "initialize":
        v = params.get("protocolVersion")
        reply(i, {"protocolVersion": v if v in VERSIONS else VERSIONS[0],
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "liz-mcp", "version": "0.1.0"}})
    elif method == "tools/list":
        reply(i, {"tools": [{"name": n, "description": d, "inputSchema": s} for n, (_, d, s) in TOOLS.items()]})
    elif method == "tools/call":
        name = params.get("name")
        if name not in TOOLS:
            reply(i, error={"code": -32602, "message": f"unknown tool {name}"})
            continue
        try:
            text, is_err = TOOLS[name][0](params.get("arguments") or {})
        except Exception as e:  # report, do not crash the server
            text, is_err = f"liz-mcp error: {e}", True
        reply(i, {"content": [{"type": "text", "text": text}], "isError": is_err})
    elif method == "ping":
        reply(i, {})
    else:
        reply(i, error={"code": -32601, "message": f"method {method} not supported"})
