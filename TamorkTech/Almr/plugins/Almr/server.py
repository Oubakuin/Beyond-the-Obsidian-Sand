import asyncio
from base64 import b64encode
import contextlib
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
import re
import shutil
import subprocess
import sys
import uuid

TITLE = '青榆 · Dsh'
URI = 'ui://Almr/chat.html'
MIME = 'text/html;profile=mcp-app'
PANEL = Path(__file__).with_name('panel.html')
ICON_FILE = PANEL.parent / 'assets' / 'almr.png'
ICONS = [{
    'src': 'data:image/png;base64,' + b64encode(ICON_FILE.read_bytes()).decode('ascii'),
    'mimeType': 'image/png',
    'sizes': ['64x64'],
}] if ICON_FILE.is_file() else []
RUNTIME = PANEL.parent / 'runtime'
DSH_BIN = RUNTIME / 'dsh' / 'node_modules' / '@deepseek-ai' / 'dsh' / 'lib' / 'bin.js'
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
PICKER = """import json, sys, tkinter as tk
from tkinter import filedialog
root = tk.Tk()
root.withdraw()
root.attributes('-topmost', True)
opts = dict(parent=root, initialdir=sys.argv[2])
paths = [filedialog.askdirectory(**opts)] if sys.argv[1] == 'cwd' else filedialog.askopenfilenames(**opts)
print(json.dumps([p for p in paths if p]))
root.destroy()
"""


class UserError(Exception):
    """Only fixed, user-visible diagnostics belong here."""


def launcher():
    configured = os.environ.get('ALMR_DSH')
    if configured:
        path = Path(configured)
        if not path.is_absolute() or not path.is_file():
            raise UserError('ALMR_DSH 必须指向存在的启动器绝对路径。')
    elif DSH_BIN.is_file():
        path = DSH_BIN
    else:
        found = shutil.which('dsh')
        if not found and os.name == 'nt' and os.environ.get('APPDATA'):
            shim = Path(os.environ['APPDATA']) / 'npm' / 'dsh.cmd'
            found = str(shim) if shim.is_file() else None
        if not found:
            return None
        path = Path(found)
    if path.suffix.lower() in {'.js', '.mjs'}:
        bundled_node = RUNTIME / 'node' / ('node.exe' if os.name == 'nt' else 'node')
        node = os.environ.get('ALMR_DSH_NODE')
        if not node:
            node = str(bundled_node) if bundled_node.is_file() else shutil.which('node')
        if not node or not Path(node).is_absolute() or not Path(node).is_file():
            raise UserError('启动 npm 版 dsh 需要可用的 Node.js。')
        return [node, str(path.resolve())]
    if os.name == 'nt':
        if path.suffix.lower() not in {'.exe', '.cmd', '.bat'}:
            raise UserError('请指定 dsh.exe 或 dsh.cmd 启动器。')
        if path.suffix.lower() in {'.cmd', '.bat'} and re.search(r'[%!&|<>^()]', str(path)):
            raise UserError('批处理启动器路径含有命令解释器特殊字符，请改用 dsh.exe。')
    return [str(path.resolve())]


def diagnose(raw):
    raw = raw.upper()
    if re.search(r'NO API KEY|MISSING_CREDENTIAL|INVALID_CREDENTIAL|INVALID_API_KEY|UNAUTHORIZED|(?:HTTP|STATUS(?: CODE)?)\s*[:=]?\s*401\b|API.?KEY.{0,30}(?:INVALID|MISSING|REQUIRED)', raw):
        return 'DeepSeek 凭据缺失或无效。请配置 API Key 后再检查连接。', True
    if re.search(r'\b429\b|RATE_LIMIT', raw):
        return 'DeepSeek 请求受限，请稍后再试。', False
    if re.search(r'\b402\b|INSUFFICIENT_BALANCE', raw):
        return 'DeepSeek 账户余额不足，请检查账户。', False
    if re.search(r'ENOTFOUND|ECONN|ETIMEDOUT|FETCH FAILED', raw):
        return 'dsh 无法连接模型服务，请检查网络和服务地址。', False
    return '', False


def config_options(options):
    result = {}
    for item in options or []:
        ident = item.get('id')
        if ident not in {'model', 'reasoning_effort'} or item.get('type') != 'select':
            continue
        choices = []
        for opt in item.get('options', []):
            group = opt.get('name', '') if 'options' in opt else ''
            for value in opt.get('options', [opt]):
                if isinstance(value.get('value'), str):
                    choices.append(dict(value=value['value'], name=value.get('name') or value['value'], group=group))
        result[ident] = dict(value=item.get('currentValue'), choices=choices)
    return result


def tool_activity(update):
    details = {key: str(update[key])[:300] for key in ('title', 'status', 'kind') if key in update}
    if isinstance(update.get('toolCallId'), str):
        details['toolCallId'] = update['toolCallId']
    for key in ('rawInput', 'rawOutput', 'locations'):
        if key in update:
            value = update[key]
            preview = json.dumps(value, ensure_ascii=False, indent=2)
            details[key] = value if len(preview) <= 12000 else preview[:12000] + '\n…'
    output = []
    for item in update.get('content') or []:
        if item.get('type') == 'content':
            block = item.get('content', {})
            if block.get('type') == 'text' and isinstance(block.get('text'), str):
                output.append(block['text'][:12001])
    if output:
        text = '\n'.join(output)
        details['output'] = text if len(text) <= 12000 else text[:12000] + '\n…'
    return details


async def terminate(proc):
    if proc.returncode is not None:
        return
    if os.name == 'nt':
        killer = await asyncio.create_subprocess_exec(
            'taskkill.exe', '/PID', str(proc.pid), '/T', '/F',
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        await killer.wait()
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
    await proc.wait()


class Session:
    def __init__(self, cwd):
        self.cwd = str(cwd)
        self.key = uuid.uuid4().hex
        self.status, self.connection, self.error = '初始化', '未验证', ''
        self.cli = self.proc = self.reader = self.stderr = self.sid = self.task = None
        self.active_sid = self.web = self.web_url = self.turn = None
        self.seq = 0
        self.pending, self.permissions, self.options = {}, {}, {}
        self.events = []
        self.usage = None
        self.diagnostic = ('', False)
        self.closing = False
        self.replied = False
        self.resumed = False
        self.session_capabilities = {}
        self.history = {}
        self.history_cursor = None
        self.probes = set()
        self.can_compact = self.can_delete = self.can_classify_history = self.auto_approve = False

    def write(self, **message):
        self.proc.stdin.write((json.dumps(dict(jsonrpc='2.0', **message)) + '\n').encode())

    async def call(self, method, timeout=25, **params):
        self.seq += 1
        request = self.seq
        future = self.pending[request] = asyncio.get_running_loop().create_future()
        try:
            self.write(id=request, method=method, params=params)
            await self.proc.stdin.drain()
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            raise UserError('dsh ACP 请求超时，请重新检测。') from None
        finally:
            self.pending.pop(request, None)

    def receive(self, message):
        request = message.get('id')
        method = message.get('method')
        if not method:
            future = self.pending.get(request)
            if future and not future.done():
                if 'error' in message:
                    tip, auth = diagnose(json.dumps(message['error']))
                    if tip:
                        self.diagnostic = (tip, auth)
                    details = message['error'].get('data')
                    kind = details.get('kind') if isinstance(details, dict) else None
                    tip = tip or {
                        'WorkspaceUnknownSessionError': '会话已不存在，请刷新历史列表。',
                        'WorkspaceSessionDeleteUnsupportedError': '当前 Dsh 存储不支持彻底删除。',
                        'WorkspaceSessionDeleteOriginError': '请从创建该子会话的主会话发起删除。',
                        'WorkspaceSessionReleaseTimeoutError': '会话仍在使用，无法彻底删除。',
                        'SessionAlreadyOwnedError': '会话正在被另一个 Dsh 进程使用。',
                        'WorkspaceSessionDeleteFailedError': 'Dsh 未能完成彻底删除，请刷新历史并核对结果。',
                    }.get(kind if isinstance(kind, str) else None, 'dsh 拒绝了请求。')
                    future.set_exception(UserError(tip))
                else:
                    future.set_result(message.get('result') or {})
            return
        params = message.get('params', {})
        sid = params.get('sessionId')
        if method == 'almr/ready' and request is None:
            self.can_compact = params.get('canCompact') is True
            self.can_delete = params.get('canDelete') is True
            self.can_classify_history = params.get('canClassifyHistory') is True
            return
        if request is not None:
            if method == 'session/request_permission':
                if sid != self.sid or self.status != '执行中' or self.closing:
                    self.write(id=request, result={'outcome': {'outcome': 'cancelled'}})
                else:
                    tool = params.get('toolCall', {})
                    details = {k: tool[k] for k in ('title', 'kind', 'locations', 'rawInput') if k in tool}
                    options = params.get('options', [])
                    self.permissions[str(request)] = (request, details, options)
                    if self.auto_approve:
                        choice = next((item['optionId'] for item in options if item.get('kind') == 'allow_once'), None)
                        if choice is not None:
                            self.answer(str(request), choice)
                            self.events.append(['工具', {'title': details.get('title', '工具操作'), 'status': '已自动审批'}])
            else:
                self.write(id=request, error={'code': -32601, 'message': 'Unsupported client method'})
            return
        if method != 'session/update':
            return
        update = params.get('update', {})
        kind = update.get('sessionUpdate')
        content = update.get('content', {})
        if sid == self.active_sid and kind == 'agent_message_chunk' and str(content.get('text', '')).strip():
            self.replied = True
        if sid != self.sid:
            return
        if kind == 'config_option_update':
            self.options = config_options(update.get('configOptions'))
        elif kind == 'usage_update':
            self.usage = {k: update[k] for k in ('used', 'size') if isinstance(update.get(k), (int, float))}
        elif kind in {'agent_message_chunk', 'agent_thought_chunk'} and content.get('type') == 'text':
            self.events.append(['回复' if kind == 'agent_message_chunk' else '思考', content.get('text', '')])
        elif kind in {'tool_call', 'tool_call_update'}:
            self.events.append(['工具', tool_activity(update)])

    async def listen(self):
        reason = 'dsh 连接已关闭。'
        try:
            async for line in self.proc.stdout:
                self.receive(json.loads(line))
            await self.proc.wait()
            reason = f'dsh 进程已退出（退出码 {self.proc.returncode}）。'
        except (ValueError, TypeError, OSError, KeyError, AttributeError):
            reason = 'dsh 返回了无法解析的 ACP 消息，请检查启动器版本。'
        finally:
            if not self.closing:
                self.status, self.connection = '断开', '未验证'
                self.error = self.diagnostic[0] or reason
                self.permissions.clear()
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(UserError(self.error or 'dsh 连接已关闭。'))

    async def drain_stderr(self):
        # Classify bounded slices in memory; never forward raw diagnostics.
        tail = b''
        while block := await self.proc.stderr.read(4096):
            data = tail + block
            tip = diagnose(data.decode(errors='replace'))
            if tip[0] and self.active_sid:
                self.diagnostic = tip
            tail = data[-160:]

    async def start(self):
        try:
            self.cli = launcher()
            if not self.cli:
                self.status = '缺少 dsh'
                self.error = '找不到 dsh 启动器。安装 DeepSeek Harness 后点击「重新检测」。'
                return
            command = [*self.cli, '--profile', 'acp']
            if len(self.cli) == 2:
                command = [self.cli[0], str(PANEL.with_name('dsh-stdio.mjs')), self.cli[1]]
            self.proc = await asyncio.create_subprocess_exec(
                *command, cwd=PANEL.parent, stdin=-1, stdout=-1, stderr=-1,
                limit=8 * 1024 * 1024, creationflags=NO_WINDOW)
            self.reader = asyncio.create_task(self.listen())
            self.stderr = asyncio.create_task(self.drain_stderr())
            hello = await self.call('initialize', protocolVersion=1, clientCapabilities={},
                                    clientInfo={'name': 'Almr', 'version': '0.1.0'})
            if hello.get('protocolVersion') != 1:
                raise UserError('dsh ACP 版本不兼容，需要 ACP v1。')
            self.session_capabilities = hello.get('agentCapabilities', {}).get('sessionCapabilities', {})
            session = await self.call('session/new', cwd=self.cwd, mcpServers=[])
            self.sid = session['sessionId']
            self.options = config_options(session.get('configOptions'))
            self.status, self.connection = '就绪', 'ACP 已连接'
        except (UserError, OSError, KeyError) as error:
            self.status = '断开'
            self.error = self.error or (str(error) if isinstance(error, UserError) else '无法启动 dsh 或创建 ACP 会话。')
            await self.close_acp()

    def answer(self, key, choice=None):
        request, _, options = self.permissions[key]
        if choice is not None and choice not in {item['optionId'] for item in options}:
            raise UserError('该审批选项已失效。')
        outcome = {'outcome': 'cancelled'} if choice is None else {'outcome': 'selected', 'optionId': choice}
        self.write(id=request, result={'outcome': outcome})
        del self.permissions[key]

    def cancel(self):
        self.status = '正在停止'
        self.write(method='session/cancel', params={'sessionId': self.active_sid})
        for key in tuple(self.permissions):
            self.answer(key)

    async def prompt(self, text, files, probe=False):
        probe_sid = None
        self.error = ''
        self.diagnostic = ('', False)
        self.replied = False
        turn = self.turn
        try:
            if probe:
                probe_session = await self.call('session/new', cwd=self.cwd, mcpServers=[])
                probe_sid = probe_session['sessionId']
                self.probes.add(probe_sid)
                options = config_options(probe_session.get('configOptions'))
                for ident in ('model', 'reasoning_effort'):
                    value = self.options.get(ident, {}).get('value')
                    if value is not None and value != options.get(ident, {}).get('value'):
                        reply = await self.call('session/set_config_option', sessionId=probe_sid,
                                                configId=ident, value=value)
                        options = config_options(reply.get('configOptions'))
                self.active_sid = probe_sid
            else:
                self.active_sid = self.sid
                self.events.append(['你', text + (('\n' + '\n'.join(p.name for p in files)) if files else '')])
            blocks = [{'type': 'text', 'text': text}] if text else []
            blocks += [{'type': 'resource_link', 'uri': p.as_uri(), 'name': p.name} for p in files]
            result = await self.call('session/prompt', timeout=None, sessionId=self.active_sid, prompt=blocks)
            stop = result.get('stopReason')
            if stop == 'cancelled':
                if turn:
                    turn['result'] = 'cancelled'
            elif stop in {'end_turn', 'max_tokens', 'max_turn_requests'} and self.replied and not self.diagnostic[1]:
                self.connection = '模型已连接'
                if turn:
                    turn['result'] = 'sent'
            else:
                raise UserError(self.diagnostic[0] or 'dsh 未返回可确认的模型回复。请检查模型设置后再试。')
            if not probe:
                self.events.append(['执行结果', {'stopReason': stop}])
        except (UserError, OSError, KeyError) as error:
            tip, auth = self.diagnostic
            message = tip or self.error or (str(error) if isinstance(error, UserError) else '模型请求中断。')
            if probe:
                self.error = message
            else:
                self.events.append(['错误', message])
                self.error = ''
            if self.status != '断开':
                self.connection = '需要 API Key' if auth else ('模型验证失败' if probe else '请求失败')
            if turn:
                turn['result'] = 'failed'
        finally:
            if probe_sid and self.status != '断开':
                with contextlib.suppress(UserError, OSError):
                    await self.call('session/close', timeout=5, sessionId=probe_sid)
                    if self.can_delete:
                        await self.call('almr/delete', timeout=5, sessionId=probe_sid)
            for key in tuple(self.permissions):
                with contextlib.suppress(OSError):
                    self.answer(key)
            self.permissions.clear()
            self.active_sid = None
            if self.status != '断开':
                self.status = '就绪'

    async def set_config(self, ident, value):
        option = self.options.get(ident, {})
        if value not in {item['value'] for item in option.get('choices', [])}:
            raise UserError('所选模型或思考强度已失效，请重新选择。')
        reply = await self.call('session/set_config_option', sessionId=self.sid, configId=ident, value=value)
        self.options = config_options(reply['configOptions'])
        self.connection = 'ACP 已连接'

    async def refresh_models(self):
        for ident in ('model', 'reasoning_effort'):
            value = self.options.get(ident, {}).get('value')
            if isinstance(value, str):
                reply = await self.call('session/set_config_option', sessionId=self.sid, configId=ident, value=value)
                options = config_options(reply['configOptions'])
                if options.get('model', {}).get('value') != self.options.get('model', {}).get('value'):
                    self.connection = 'ACP 已连接'
                self.options = options
                return
        raise UserError('dsh 尚未提供可刷新的模型设置。')

    async def list_history(self, more=False, all_dirs=False):
        if 'list' not in self.session_capabilities:
            raise UserError('当前 dsh 版本不支持 ACP 历史列表。')
        params = {} if all_dirs else {'cwd': self.cwd}
        if more:
            if not self.history_cursor:
                return
            params['cursor'] = self.history_cursor
        page = await self.call('session/list', **params)
        entries = [{k: entry[k] for k in ('sessionId', 'cwd', 'title', 'updatedAt') if k in entry}
                   for entry in page['sessions']]
        if self.can_classify_history:
            for offset in range(0, len(entries), 16):
                batch = entries[offset:offset + 16]
                try:
                    info = await self.call('almr/historyInfo', timeout=3, sessionIds=[entry['sessionId'] for entry in batch])
                except (UserError, OSError):
                    break
                for entry, kind in zip(batch, info.get('kinds', [])):
                    entry['kind'] = kind
        for entry in entries:
            if entry['sessionId'] in self.probes:
                entry['kind'] = 'probe'
        if not more:
            self.history.clear()
        self.history.update((entry['sessionId'], entry) for entry in entries)
        self.history_cursor = page.get('nextCursor')

    async def resume(self, session_id):
        if 'resume' not in self.session_capabilities or session_id not in self.history:
            raise UserError('该会话无法恢复，请刷新历史列表。')
        cwd = self.history[session_id]['cwd']
        if not Path(cwd).is_dir():
            raise UserError('该会话原来的工作目录已不存在。')
        result = await self.call('session/resume', sessionId=session_id, cwd=cwd, mcpServers=[])
        previous = self.sid
        self.activate(session_id, cwd, result, resumed=True)
        with contextlib.suppress(UserError, OSError):
            await self.call('session/close', timeout=4, sessionId=previous)

    def activate(self, session_id, cwd, result, resumed=False):
        self.sid, self.cwd, self.key = session_id, cwd, uuid.uuid4().hex
        self.options = config_options(result.get('configOptions'))
        self.events.clear()
        self.error, self.connection = '', 'ACP 已连接'
        self.usage = self.turn = None
        self.resumed, self.auto_approve = resumed, False
        self.history.clear()
        self.history_cursor = None

    async def delete(self, session_id, confirmation):
        if not self.can_delete or not session_id or confirmation != session_id:
            raise UserError('请确认要彻底删除的会话。')
        if session_id == self.sid:
            result = await self.call('session/new', cwd=self.cwd, mcpServers=[])
            self.activate(result['sessionId'], self.cwd, result)
            try:
                await self.call('session/close', sessionId=session_id)
            except (UserError, OSError):
                self.error = '无法关闭原会话，未执行彻底删除。'
                return
        elif session_id not in self.history:
            raise UserError('该会话已不在列表中，请刷新后再删除。')
        try:
            result = await self.call('almr/delete', sessionId=session_id)
            if session_id not in result['deleted']:
                raise UserError('Dsh 未确认该会话已删除。')
            for ident in result['deleted']:
                self.history.pop(ident, None)
            self.events.append(['提示', '会话已彻底删除。'])
        except (UserError, OSError) as error:
            self.error = str(error) if isinstance(error, UserError) else '无法确认会话删除结果，请刷新历史。'

    async def compact(self):
        try:
            result = await self.call('almr/compact', timeout=None, sessionId=self.sid)
            self.events.append(['提示', f"已压缩 {result['items']} 条历史记录。" if result['items'] else '当前没有可压缩的上下文。'])
            if result['items']:
                self.usage = None
        except (UserError, OSError, KeyError):
            self.error = 'Dsh 未能完成上下文压缩。'
        finally:
            if self.status != '断开':
                self.status = '就绪'

    async def open_settings(self):
        if not self.cli:
            raise UserError('请先安装 dsh 并重新检测。')
        if self.web and self.web.returncode is None:
            if self.web_url:
                await asyncio.to_thread(os.startfile, self.web_url)
                return
            raise UserError('官方设置正在启动，请稍后重试。')
        self.web_url = None
        self.web = await asyncio.create_subprocess_exec(
            *self.cli, '--profile', 'web', '--host', '127.0.0.1', '--port', '0', '--no-open',
            cwd=PANEL.parent, stdin=subprocess.DEVNULL, stdout=-1, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        self.web_reader = asyncio.create_task(self.read_web(self.web))

    async def read_web(self, proc):
        try:
            async with asyncio.timeout(25):
                async for line in proc.stdout:
                    line = re.sub(rb'\x1b\[[0-?]*[ -/]*[@-~]', b'', line)
                    match = re.search(rb'https?://127\.0\.0\.1:\d{1,5}(?:[/?#][^\s"<>]*)?(?=\s|$)', line)
                    if match:
                        url = match[0].decode('ascii')
                        parsed = urlsplit(url)
                        if parsed.hostname != '127.0.0.1' or not parsed.port:
                            continue
                        self.web_url = url
                        await asyncio.to_thread(os.startfile, self.web_url)
                        break
                else:
                    raise UserError('官方设置进程已退出。')
            while await proc.stdout.read(8192):
                pass
        except (TimeoutError, OSError, ValueError, UserError):
            self.error = '无法打开官方设置。可在终端运行 dsh --profile web，再打开「设置 → 模型」。'
            await terminate(proc)

    async def close_acp(self):
        self.closing = True
        if self.proc and self.proc.returncode is None:
            with contextlib.suppress(UserError, OSError):
                if self.active_sid:
                    self.cancel()
                if self.sid and not self.reader.done():
                    await self.call('session/close', timeout=4, sessionId=self.sid)
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), 4)
            except TimeoutError:
                await terminate(self.proc)
        await asyncio.gather(*(t for t in (self.reader, self.stderr) if t), return_exceptions=True)

    async def close(self):
        if self.task and not self.task.done() and self.status == '初始化':
            await self.task
        await self.close_acp()
        if self.task:
            await asyncio.gather(self.task, return_exceptions=True)
        if self.web:
            await terminate(self.web)
            await asyncio.gather(self.web_reader, return_exceptions=True)

    def snapshot(self, args):
        cursor = args.get('cursor', 0) if args.get('key') == self.key else 0
        return dict(key=self.key, index=cursor, events=self.events[cursor:cursor + 100],
                    sessionId=self.sid, canCompact=self.can_compact, canDelete=self.can_delete,
                    autoApprove=self.auto_approve,
                    resumed=self.resumed, history=list(self.history.values()), historyMore=bool(self.history_cursor),
                    canList='list' in self.session_capabilities, canResume='resume' in self.session_capabilities,
                    cwd=self.cwd, status=self.status, connection=self.connection, error=self.error,
                    options=self.options, usage=self.usage, turn=dict(self.turn) if self.turn else None,
                    permissions={key: {'tool': details, 'options': options} for key, (_, details, options) in self.permissions.items()},
                    launcher=bool(self.cli), files=bool(self.sid and self.status != '断开'),
                    canStop=bool(self.active_sid and self.status in {'执行中', '正在检查'}),
                    settingsOpen=bool(self.web and self.web.returncode is None),
                    settingsStarting=bool(self.web and self.web.returncode is None and not self.web_url))


session = None


async def pick(kind, cwd):
    proc = await asyncio.create_subprocess_exec(
        sys.executable, '-I', '-B', '-c', PICKER, kind, cwd, stdout=-1,
        stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 120)
    except TimeoutError:
        await terminate(proc)
        return []
    if proc.returncode:
        raise UserError('无法打开本地文件选择器。')
    return json.loads(out)


async def action(args):
    global session
    op = args.get('op', 'read')
    if session is None:
        session = Session(Path(os.environ.get('ALMR_CWD', str(Path.home()))))
        session.task = asyncio.create_task(session.start())
    current = session
    if op != 'read' and args.get('key') != current.key:
        raise UserError('会话已变更，请刷新面板。')
    ready = current.status == '就绪'
    idle = ready or current.status in {'断开', '缺少 dsh'}
    if op in {'reset', 'detect'} and idle:
        cwd = Path(args.get('cwd', current.cwd))
        if not cwd.is_absolute() or not cwd.is_dir():
            raise UserError('请选择存在的绝对工作目录。')
        candidate = Session(cwd.resolve())
        await current.close()
        session = candidate
        session.task = asyncio.create_task(session.start())
    elif op == 'settings' and idle:
        await current.open_settings()
    elif op == 'closeSettings' and current.web:
        # Stop the process before allowing a new configuration window.
        await terminate(current.web)
        await asyncio.gather(current.web_reader, return_exceptions=True)
        current.web = None
    elif op == 'pick' and idle:
        kind = args.get('kind')
        if kind not in {'cwd', 'files'} or (kind == 'files' and not ready):
            raise UserError('当前会话不能选择文件。')
        return dict(paths=await pick(kind, current.cwd))
    elif op in {'probe', 'send'} and ready:
        probe = op == 'probe'
        text = '只回复 OK。无需使用工具。' if probe else args.get('text', '')
        files = [Path(p) for p in args.get('files', [])] if not probe else []
        if len(files) > 20 or any(not p.is_absolute() or not p.is_file() for p in files):
            raise UserError('请选择有效的本地文件，单条消息最多引用 20 个。')
        if not text.strip() and not files:
            raise UserError('请输入消息或选择引用文件。')
        current.turn = None if probe else {'id': args['turnId'], 'result': 'pending'}
        current.status = '正在检查' if probe else '执行中'
        current.task = asyncio.create_task(current.prompt(text, files, probe))
    elif op == 'config' and ready:
        current.error = ''
        await current.set_config(args.get('configId'), args.get('value'))
    elif op == 'refreshModels' and ready:
        current.error = ''
        await current.refresh_models()
    elif op == 'history' and ready:
        await current.list_history(args.get('more', False), args.get('scope') == 'all')
    elif op == 'resume' and ready:
        await current.resume(args.get('sessionId'))
    elif op == 'approval' and ready and isinstance(args.get('autoApprove'), bool):
        current.auto_approve = args['autoApprove']
    elif op == 'delete' and ready:
        current.error = ''
        await current.delete(args.get('sessionId'), args.get('confirmSessionId'))
    elif op == 'compact' and ready and current.can_compact:
        current.error = ''
        current.status = '正在压缩上下文'
        current.task = asyncio.create_task(current.compact())
    elif op == 'stop' and current.status in {'执行中', '正在检查'} and current.active_sid:
        current.cancel()
    elif op == 'answer' and args.get('request') in current.permissions:
        current.answer(args['request'], args.get('choice'))
    elif op != 'read':
        raise UserError('当前状态无法执行此操作，请等待或重新检测。')
    return session.snapshot(args)


def tool(name, entry=False):
    props = {k: {'type': 'string'} for k in
             'op key cwd kind text turnId configId value request choice scope sessionId confirmSessionId'.split()}
    for field in ('more', 'autoApprove'):
        props[field] = {'type': 'boolean'}
    props['cursor'] = {'type': 'integer', 'minimum': 0}
    props['files'] = {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 20}
    meta = {'ui': {'resourceUri': URI, 'visibility': ['app']}, 'ui/resourceUri': URI}
    if entry:
        meta['openai/ui'] = {'entrypoints': [{'type': 'global'}]}
    result = dict(name=name, title=TITLE, description='DeepSeek Harness 本地对话',
                  inputSchema={'type': 'object', 'properties': {} if entry else props, 'additionalProperties': False},
                  _meta=meta, annotations={'readOnlyHint': entry, 'openWorldHint': True})
    if entry and ICONS:
        result['icons'] = ICONS
    return result


async def rpc(method, params):
    resource = dict(uri=URI, name=TITLE, mimeType=MIME)
    if method == 'initialize':
        return dict(protocolVersion=params['protocolVersion'], capabilities={'tools': {}, 'resources': {}},
                    serverInfo={'name': 'Almr', 'version': '0.1.0', 'icons': ICONS})
    if method == 'ping':
        return {}
    if method == 'resources/list':
        return {'resources': [resource]}
    if method == 'resources/templates/list':
        return {'resourceTemplates': []}
    if method == 'resources/read' and params.get('uri') == URI:
        return {'contents': [dict(resource, text=PANEL.read_text(encoding='utf-8'))]}
    if method == 'tools/list':
        return {'tools': [tool('Almr_open', True), tool('Almr_panel')]}
    if method == 'tools/call' and params.get('name') in {'Almr_open', 'Almr_panel'}:
        try:
            data = await action({} if params['name'] == 'Almr_open' else params.get('arguments', {}))
        except UserError as error:
            data = {'error': str(error)}
        except (OSError, ValueError, TypeError, KeyError):
            data = {'error': '本地操作失败，请核对工作目录、启动器和面板状态。'}
        return {'content': [], 'structuredContent': data}
    raise ValueError('未知 MCP 方法')


async def main():
    try:
        while line := await asyncio.to_thread(sys.stdin.readline):
            message = {}
            try:
                message = json.loads(line)
                if 'id' not in message:
                    continue
                reply = {'result': await rpc(message['method'], message.get('params', {}))}
            except (ValueError, KeyError, TypeError):
                reply = {'error': {'code': -32603, 'message': 'MCP 请求无效。'}}
            print(json.dumps(dict(jsonrpc='2.0', id=message.get('id'), **reply)), flush=True)
    finally:
        if session:
            await session.close()


if __name__ == '__main__':
    asyncio.run(main())

