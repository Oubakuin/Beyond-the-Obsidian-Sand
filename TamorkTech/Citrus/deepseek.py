"""Read-only DeepSeek balance lookup for the Citrus dashboard."""
import json
import os
import re
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def api_key():
    tools = Path(os.environ.get("AGENT_TOOLS", Path.home() / "Agents" / "AgentTools"))
    home = Path(os.environ.get("DSH_HOME", tools / "dsh" / "data"))
    try:
        document = (home / ".credentials.yaml").read_text("utf-8-sig")
    except FileNotFoundError:
        document = ""
    # Dsh writes simple scalar references under the top-level refs mapping.
    refs = re.search(r"^refs:[ \t]*\n((?:[ \t]+[^\n]*\n?)*)", document, re.M)
    if refs:
        match = re.search(r"""^  DEEPSEEK_API_KEY: +(["']?)([A-Za-z0-9._-]+)\1[ \t]*$""",
                          refs[1], re.M)
        if match:
            return match[2]
    return os.environ.get("DEEPSEEK_API_KEY")


def balance():
    try:
        key = api_key()
        if not key:
            return {"error": "请在青榆的官方模型设置中配置 DeepSeek API Key"}
        request = Request("https://api.deepseek.com/user/balance",
                          headers={"Authorization": "Bearer " + key})
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            body = json.load(response)
        fields = ("currency", "total_balance", "granted_balance", "topped_up_balance")
        rows = [{name: row[name] for name in fields} for row in body["balance_infos"]]
        if not rows or not all(isinstance(v, str) for row in rows for v in row.values()):
            raise ValueError
        return {"balances": rows}
    except HTTPError as err:
        return {"error": f"余额查询失败（HTTP {err.code}）"}
    except (OSError, ValueError, KeyError, TypeError):
        return {"error": "无法读取凭据或获取余额，请检查青榆配置和网络"}
