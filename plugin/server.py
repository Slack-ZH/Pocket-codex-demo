#!/usr/bin/env python3
"""Pocket Codex desktop MCP bridge using the existing local app-server bridge."""
from __future__ import annotations
import asyncio, json, sys, os
from pathlib import Path

PROJECT = Path(__file__).resolve().parent / 'runtime'
sys.path[:0] = [str(PROJECT), str(PROJECT/'vendor')]
from pocket import Friendly

# Desktop sidebar entries can outlive the plugin build that registered them.
# Keep one stable URI and serve the current HTML for previously shipped entries.
UI_URI = "ui://pocket-codex/settings.html"
UI_ALIASES = frozenset(
    f"ui://pocket-codex/settings-v{version}.html" for version in (50, 51, 52, 53, 54)
)
UI_PATH = Path(__file__).with_name("ui") / "pocket-codex.html"
UI_META = {
    "ui": {"resourceUri": UI_URI, "visibility": ["app","model"]},
    "openai/ui": {"entrypoints": [{"type": "global"},{"type":"thread"}]},
}

TOOLS = [
    {"name":"pocket_open","title":"Pocket Codex","description":"Open the desktop settings for phone connectivity, pairing and notifications.","inputSchema":{"type":"object","properties":{},"additionalProperties":False},"_meta":UI_META},
    {"name":"pocket_status","description":"Check desktop and paired phone connection status.","inputSchema":{"type":"object","properties":{},"additionalProperties":False}},
    {"name":"pocket_list_threads","description":"List recent Codex conversations visible to Pocket Codex.","inputSchema":{"type":"object","properties":{},"additionalProperties":False}},
    {"name":"pocket_read_thread","description":"Read one conversation and its current state.","inputSchema":{"type":"object","properties":{"thread_id":{"type":"string"}},"required":["thread_id"],"additionalProperties":False}},
    {"name":"pocket_send_message","description":"Send a message to a Codex conversation. Use queue=true when the desktop turn is running.","inputSchema":{"type":"object","properties":{"thread_id":{"type":"string"},"text":{"type":"string"},"revision":{"type":["string","integer"]},"queue":{"type":"boolean"},"model":{"type":"string"},"effort":{"type":"string"}},"required":["thread_id","text"],"additionalProperties":False}},
    {"name":"pocket_get_approvals","description":"List pending Pocket Codex approvals.","inputSchema":{"type":"object","properties":{"thread_id":{"type":"string"}},"additionalProperties":False}},
    {"name":"pocket_decide_approval","description":"Accept or decline a reviewed Pocket Codex approval.","inputSchema":{"type":"object","properties":{"thread_id":{"type":"string"},"key":{"type":"string"},"decision":{"type":"string","enum":["accept","decline"]}},"required":["thread_id","key","decision"],"additionalProperties":False}},
    {"name":"pocket_get_draft","description":"Read a synchronized draft.","inputSchema":{"type":"object","properties":{"thread_id":{"type":"string"}},"required":["thread_id"],"additionalProperties":False}},
    {"name":"pocket_set_draft","description":"Update a synchronized draft without sending a turn.","inputSchema":{"type":"object","properties":{"thread_id":{"type":"string"},"text":{"type":"string"},"revision":{"type":["string","integer"]}},"required":["thread_id","text"],"additionalProperties":False}},
]

TOOLS.extend([
    {"name":"pocket_settings","title":"手机连接设置","description":"Change phone access or notifications from the local settings page.",
     "inputSchema":{"type":"object","properties":{
        "action":{"type":"string","enum":["probe_shared","connect","disconnect","restart","revoke","configure","clear_config","temporary","startup","notify_tasks","notify_approvals"]},
        "enabled":{"type":"boolean"},"confirm":{"type":"string"},"revision":{"type":"string"}},
        "required":["action","revision"],"additionalProperties":False},
     "_meta":{"ui":{"visibility":["app"]}}},
    {"name":"pocket_pair_qr","title":"显示配对二维码","description":"Render a pairing QR in the local settings view only.",
     "inputSchema":{"type":"object","properties":{},"additionalProperties":False},
     "_meta":{"ui":{"visibility":["app"]}}}
])

TOOLS.append({"name":"pocket_desktop_drafts","title":"同步草稿","description":"Edit a mobile draft in the local settings panel.",
    "inputSchema":{"type":"object","properties":{"thread_id":{"type":"string"},"text":{"type":"string","maxLength":12000},"revision":{"type":["string","integer"]}},"additionalProperties":False},
    "_meta":{"ui":{"visibility":["app"]}}})

for t in TOOLS:
    t["annotations"]={"readOnlyHint":t["name"] not in {"pocket_settings","pocket_desktop_drafts","pocket_send_message","pocket_set_draft","pocket_decide_approval"}}
    t.setdefault("_meta",{"ui":{"visibility":["model","app"]}})

def mcp_result(value):
    if "_drafts" in value:
        return {"content":[],"_meta":{"drafts":value["_drafts"]}}
    if "_qr" in value:
        return {"content":[],"_meta":{"matrix":value["_qr"]}}
    return {"content":[{"type":"text","text":json.dumps(value,ensure_ascii=False)}],"structuredContent":value}

async def call_host(host, name, args):
    bridge = host.bridge
    if name == "pocket_list_threads":
        return await bridge.handle({"op":"list"})
    tid = args.get("thread_id")
    if name == "pocket_get_approvals":
        return {"pending":bridge.approvals_for_phone(tid,True)}
    if not isinstance(tid, str) or not tid:
        raise Friendly("thread_id 不能为空。")
    if name == "pocket_read_thread": return await bridge.handle({"op":"read","id":tid})
    if name == "pocket_send_message":
        d = {"op":"send","id":tid,"text":args.get("text",""),"queue":bool(args.get("queue",False))}
        if "revision" in args: d["draftRev"]=args["revision"]
        if args.get("model") and not bridge.models: await bridge.handle({"op":"models"})
        if args.get("model"): d["model"] = args["model"]
        if args.get("effort"): d["effort"] = args["effort"]
        return await bridge.handle(d)

    if name == "pocket_decide_approval": return await bridge.handle({"op":"decide","id":tid,"key":args.get("key"),"decision":args.get("decision")})
    if name == "pocket_get_draft": return await bridge.handle({"op":"draft","id":tid})
    if name == "pocket_set_draft":
        d = {"op":"draft","id":tid,"text":args.get("text","")}
        if "revision" in args: d["rev"] = args["revision"]
        return await bridge.handle(d)
    raise Friendly("不支持的 Pocket Codex 工具。")

def resource_result(uri=UI_URI):
    if not isinstance(uri, str) or (uri != UI_URI and uri not in UI_ALIASES):
        raise Friendly("未知的 UI 资源 URI。")
    if not UI_PATH.exists():
        raise Friendly("Pocket Codex UI 资源不存在。")
    return {"contents":[{"uri":uri,"mimeType":"text/html;profile=mcp-app","text":UI_PATH.read_text(encoding="utf-8")}]}

from relay import Service, mark

async def main():
    service = Service(call_host)
    mark("stdio")
    try:
        while True:
            line = await asyncio.to_thread(sys.stdin.readline)
            if not line: break
            try: request = json.loads(line)
            except Exception: continue
            if request.get("method","").startswith("notifications/"): continue
            request_id = request.get("id")
            try:
                method = request.get("method")
                if method == "initialize":
                    output = {"protocolVersion":"2025-06-18","capabilities":{"tools":{"listChanged":False},"resources":{"subscribe":False,"listChanged":False}},"serverInfo":{"name":"pocket-codex","version":"0.5.8"}}
                elif method == "ping": output = {}
                elif method == "prompts/list": output = {"prompts":[]}
                elif method == "tools/list": mark("tools/list"); output = {"tools":TOOLS}
                elif method == "resources/templates/list": output = {"resourceTemplates":[]}
                elif method == "resources/list": output = {"resources":[{"uri":UI_URI,"name":"Pocket Codex sidebar app","description":"Pocket Codex desktop connection settings.","mimeType":"text/html;profile=mcp-app"}]}
                elif method == "resources/read":
                    params = request.get("params") or {}
                    output = resource_result(params.get("uri"))
                    mark("resources/read")
                elif method == "tools/call":
                    params = request.get("params") or {}
                    output = mcp_result(await service.call(params.get("name",""), params.get("arguments") or {}))
                else: raise Friendly("不支持的 MCP 方法。")
                if request_id is not None: print(json.dumps({"jsonrpc":"2.0","id":request_id,"result":output},ensure_ascii=False),flush=True)
            except Exception as exc:
                if request_id is not None:
                    msg=str(exc) if isinstance(exc,Friendly) else "操作失败，请刷新后核对连接。"
                    mark("request-error")
                    failure={"result":{"isError":True,"content":[{"type":"text","text":msg}]}} if method=="tools/call" else {"error":{"code":-32601,"message":msg}}
                    print(json.dumps({"jsonrpc":"2.0","id":request_id,**failure},ensure_ascii=False),flush=True)
    finally:
        await service.close()

async def background():
    service = Service(call_host)
    try:
        await service.call("pocket_status",{})
        if service.guard:
            # Keep the owner alive across failed attempts. Controller owns retries,
            # including the first tunnel after login, without another status call.
            mark("background")
            await asyncio.Event().wait()
    finally:
        await service.close()

if __name__ == "__main__":
    if "--background" in sys.argv:
        asyncio.run(background())
        raise SystemExit(0)
    if "--describe" in sys.argv:
        print(json.dumps({"name":"pocket-codex","tools":TOOLS},ensure_ascii=False))
        raise SystemExit(0)
    try: asyncio.run(main())
    except Exception as exc:
        print("Pocket Codex MCP server:", exc, file=sys.stderr)
        sys.exit(1)

