from base64 import b64encode
import json,sys
import os
import re
import subprocess
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from deepseek import balance
from metrics import Reader
reader=Reader()
URI="ui://Citrus/dashboard-v6.html"
MIME="text/html;profile=mcp-app"
UID=r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
AGY_DIR = Path(os.environ.get("AGENT_TOOLS", str(Path.home() / "AgentTools")))
AGY_USAGE = [
    str(AGY_DIR / "pwsh" / "pwsh.exe"), "-NoProfile", "-NonInteractive",
    "-File", str(AGY_DIR / "agy" / "agy.ps1"), "-NoConsoleWindow", "usage", "--json",
]
ICON_FILE = Path(__file__).with_name("assets") / "citrus.png"
ICONS = [{
    "src": "data:image/png;base64," + b64encode(ICON_FILE.read_bytes()).decode("ascii"),
    "mimeType": "image/png",
    "sizes": ["64x64"],
}] if ICON_FILE.is_file() else []


def tool(name,entry=False):
    meta={"ui":{"resourceUri":URI,"visibility":["app"]},"ui/resourceUri":URI}
    if entry:
        meta["openai/ui"]={"entrypoints":[{"type":"global"}]}
    schema={"type":"object","properties":{},"additionalProperties":False}
    remote = name in ("Citrus_antigravity_usage", "Citrus_deepseek_balance")
    result = dict(name=name,title="Antigravity 额度" if remote else "紫柚 · 监控阀",
                description="查询已登录账户的 Antigravity 额度" if remote else "只读本地用量快照",
                inputSchema=schema,
                annotations=dict(readOnlyHint=True,destructiveHint=False,openWorldHint=remote),_meta=meta)
    if name == "Citrus_deepseek_balance":
        result.update(title="DeepSeek 余额", description="使用青榆的官方 API Key 查询账户余额")
    if entry and ICONS:
        result["icons"] = ICONS
    return result


def _run_usage(out, err, timeout_ms=25000):
    # Keep even descendants that allocate a new console off the interactive desktop.
    import ctypes as ct
    import msvcrt
    import uuid
    from ctypes import wintypes as w

    class Startup(ct.Structure):
        _fields_ = [
            ("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR),
            ("title", w.LPWSTR), ("geometry", w.DWORD * 7), ("flags", w.DWORD),
            ("show", w.WORD), ("reserved_size", w.WORD), ("reserved_data", w.LPVOID),
            ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE),
        ]

    class Process(ct.Structure):
        _fields_ = [("handle", w.HANDLE), ("thread", w.HANDLE),
                    ("pid", w.DWORD), ("tid", w.DWORD)]

    user = ct.WinDLL("user32", use_last_error=True)
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.restype = w.HANDLE
    user.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD, w.DWORD, w.LPVOID]
    user.CloseDesktop.argtypes = [w.HANDLE]
    kernel.CreateProcessW.argtypes = [w.LPCWSTR, w.LPWSTR, w.LPVOID, w.LPVOID, w.BOOL,
                                     w.DWORD, w.LPVOID, w.LPCWSTR, ct.POINTER(Startup),
                                     ct.POINTER(Process)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, ct.POINTER(w.DWORD)]
    kernel.TerminateProcess.argtypes = [w.HANDLE, w.UINT]

    name = "CitrusUsage_" + uuid.uuid4().hex
    desktop = user.CreateDesktopW(name, None, None, 0, 0x0002, None)  # DESKTOP_CREATEWINDOW
    if not desktop:
        raise ct.WinError(ct.get_last_error())
    proc = Process()
    try:
        with open(os.devnull, "rb") as null:
            handles = [msvcrt.get_osfhandle(f.fileno()) for f in (null, out, err)]
            info = Startup(cb=ct.sizeof(Startup), desktop=name, flags=0x101, show=0,
                           stdin=handles[0], stdout=handles[1], stderr=handles[2])
            command = ct.create_unicode_buffer(subprocess.list2cmdline(AGY_USAGE))
            try:
                for handle in handles:
                    os.set_handle_inheritable(handle, True)
                if not kernel.CreateProcessW(AGY_USAGE[0], command, None, None, True,
                                             subprocess.CREATE_NO_WINDOW, None,
                                             str(AGY_DIR / "agy"), ct.byref(info), ct.byref(proc)):
                    raise ct.WinError(ct.get_last_error())
            finally:
                for handle in handles:
                    os.set_handle_inheritable(handle, False)
        status = kernel.WaitForSingleObject(proc.handle, timeout_ms)
        if status == 258:  # WAIT_TIMEOUT
            taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
            try:
                subprocess.run([str(taskkill), "/PID", str(proc.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               timeout=3, creationflags=subprocess.CREATE_NO_WINDOW)
            except (OSError, subprocess.TimeoutExpired):
                pass
            finally:
                kernel.TerminateProcess(proc.handle, 1)
            return None
        code = w.DWORD()
        if status or not kernel.GetExitCodeProcess(proc.handle, ct.byref(code)):
            raise ct.WinError(ct.get_last_error())
        return code.value
    finally:
        if proc.thread:
            kernel.CloseHandle(proc.thread)
        if proc.handle:
            kernel.CloseHandle(proc.handle)
        user.CloseDesktop(desktop)


def antigravity_usage():
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            code = _run_usage(out, err)
            if code is None:
                return {"error": "查询超时"}

        except OSError:
            return {"error": "无法启动 agy，请检查本机启动器"}
        out.seek(0)
        err.seek(0)
        output = out.read().decode("utf-8-sig", errors="replace")
        diagnostics = err.read().decode("utf-8", errors="replace")

    if code:
        if re.search(r"\b429\b|rate.limit|resource_exhausted|quota exhausted", output + diagnostics, re.I):
            return {"error": "Antigravity 返回 429、限流或配额耗尽，查询已停止"}
        if re.search(r"please sign in|not logged in", output + diagnostics, re.I):
            return {"error": "agy 无法读取登录状态，请检查本机 Antigravity 登录"}
        return {"error": f"agy 查询失败（退出码 {code}）"}

    try:
        reply = json.loads(output)
        if reply["status"] != "SUCCESS" or reply["command"]["name"] != "usage":
            raise ValueError
        groups = reply["command"]["data"]["groups"]
        if not isinstance(groups, list):
            raise ValueError
        if not groups:
            return {"error": "Antigravity 暂未返回额度数据"}
        return {"groups": groups}
    except (ValueError, KeyError, TypeError):
        return {"error": "无法读取 agy 返回的额度数据"}

def card_expiry():
    from datetime import datetime
    try:
        entries=json.loads(Path(__file__).with_name("reset-cards.json").read_text("utf-8-sig"))
        if not isinstance(entries,list):return None
        dates=[datetime.fromisoformat(x) for x in entries]
        if any(d.tzinfo is None for d in dates):return None
        return sorted(int(d.timestamp()*1000) for d in dates)
    except (OSError,ValueError,TypeError,OverflowError):
        return None

def rpc(m):
    method=m["method"];p=m.get("params") or {}
    if method=="initialize":return dict(protocolVersion=p["protocolVersion"] if p.get("protocolVersion") in ["2024-11-05","2025-03-26","2025-06-18","2025-11-25"] else "2025-11-25",capabilities={"tools":{},"resources":{}},serverInfo=dict(name="Citrus",version="0.5.0",icons=ICONS))
    if method=="ping":return {}
    if method=="tools/list":return {"tools":[tool("Citrus_open",True),tool("Citrus_read"),tool("Citrus_antigravity_usage"),tool("Citrus_deepseek_balance")]}
    res=dict(uri=URI,mimeType=MIME,name="紫柚 · 监控阀")
    if method=="resources/list":return {"resources":[res]}
    if method=="resources/templates/list":return {"resourceTemplates":[]}
    if method=="resources/read" and p["uri"]==URI:return {"contents":[dict(res,text=Path(__file__).with_name("panel.html").read_text("utf8"))]}
    if method=="tools/call" and p["name"]=="Citrus_deepseek_balance":
        return dict(content=[], structuredContent=balance())
    if method=="tools/call" and p["name"]=="Citrus_antigravity_usage":
        return dict(content=[],structuredContent=antigravity_usage())
    if method=="tools/call" and p["name"] in ("Citrus_open","Citrus_read"):
        data=reader.read()
        data["cardExpiry"]=card_expiry()
        return dict(content=[],structuredContent=data)
    raise LookupError
if __name__=="__main__":
    for line in sys.stdin:
        m={}
        try:
            m=json.loads(line)
            if "id" not in m:continue
            reply={"result":rpc(m)}
        except LookupError:reply={"error":{"code":-32601,"message":"Unknown method or resource"}}
        except Exception:reply={"error":{"code":-32603,"message":"Invalid request or data"}}
        print(json.dumps(dict(jsonrpc="2.0",id=m.get("id"),**reply)),flush=True)
