import asyncio as aio
from base64 import b64encode
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import re

ROOT = Path(os.environ.get("AGENT_TOOLS", str(Path.home() / "AgentTools")))
CLI = [str(ROOT/'pwsh/pwsh.exe'), '-NoProfile', '-NonInteractive', '-File', str(ROOT/'agy/agy.ps1')]
URI = 'ui://Guaiac/chat.html'
MIME = 'text/html;profile=mcp-app'
PANEL = Path(__file__).with_name('panel.html')
FLAGS = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
DIALOG = """import tkinter as tk, json,sys
from tkinter import filedialog as d
r=tk.Tk()
r.withdraw()
r.attributes('-topmost',True)
kw=dict(parent=r,initialdir=sys.argv[2])
print(json.dumps(d.askopenfilenames(**kw) if sys.argv[1]=='files' else [d.askdirectory(**kw)]))
r.destroy()
"""

async def capture(args, cwd, timeout=35):
    p = await aio.create_subprocess_exec(*args,cwd=cwd,stdout=-1,stderr=-1,stdin=-3,creationflags=FLAGS)
    try:
        out, err = await aio.wait_for(p.communicate(),timeout)
    finally:
        if p.returncode is None:
            p.kill()
            await p.wait()
    if p.returncode:
        raise RuntimeError((err or out).decode('utf8','replace')[-1200:] or f'退出码 {p.returncode}')
    return out.decode('utf8').strip()

class Session:
    def __init__(self,cwd):
        self.cwd = str(Path(cwd).resolve())
        self.key = uuid.uuid4().hex
        self.events, self.pending, self.permissions = [], {}, {}
        self.models, self.commands = {}, []
        self.proc = self.sid = self.usage = self.task = None
        self.status, self.version, self.selected = '初始化', '', ''
        self.seq = 0
        self.closing = False
        self.auto_approve = True
        self.title = '新对话'

    def event(self,kind,value):
        self.events.append([kind,value])

    def write(self,**message):
        self.proc.stdin.write((json.dumps(dict(jsonrpc='2.0',**message))+'\n').encode())

    async def call(self,method,params,timeout=30):
        self.seq += 1
        i = self.seq
        future = self.pending[i] = aio.get_running_loop().create_future()
        try:
            self.write(method=method,id=i,params=params)
            return await aio.wait_for(future,timeout)
        except TimeoutError:
            raise RuntimeError(method+' 超时')
        finally:
            self.pending.pop(i,None)

    def receive(self,m):
        i = m.get('id')
        if 'method' not in m:
            f = self.pending.get(i)
            if f and not f.done():
                if 'error' in m:
                    f.set_exception(RuntimeError(json.dumps(m['error'],ensure_ascii=False)))
                else:
                    f.set_result(m['result'])
            return
        p = m.get('params',{})
        if m.get('method')=='session/update' and self.sid is not None and p.get('sessionId')!=self.sid:
            return
        if 'id' in m:
            if m['method']=='session/request_permission' and p.get('sessionId')==self.sid:
                key = str(i)
                self.permissions[key] = (i,p)
                if self.closing or self.status=='正在取消':
                    self.answer(key,None)
                else:
                    self.try_approve(key)
            else:
                self.write(id=i,error=dict(code=-32601,message='Unsupported client method'))
            return
        if m['method']!='session/update':
            self.event(m['method'],p)
            return
        u = p['update']
        kind = u['sessionUpdate']
        if kind=='usage_update':
            self.usage = u
        elif kind=='available_commands_update':
            self.commands = [x['name'] for x in u['availableCommands']]
        elif kind=='config_option_update':
            self.options = u['configOptions']
        elif kind=='session_info_update':
            self.title = u.get('title') or self.title
        elif kind in ('user_message_chunk','agent_message_chunk','agent_thought_chunk') and u['content']['type']=='text':
            self.event({'user_message_chunk':'你','agent_message_chunk':'回复','agent_thought_chunk':'思考'}[kind],u['content']['text'])
        else:
            self.event(kind,u)

    async def listen(self):
        reason = ''
        try:
            async for line in self.proc.stdout:
                self.receive(json.loads(line))
            reason = f'agy 已退出，退出码 {await self.proc.wait()}'
        except Exception as e:
            reason = 'ACP 协议错误 '+str(e)
        finally:
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(RuntimeError(reason))
            if not self.closing:
                self.event('错误',reason)
                self.status='断开'
                self.permissions.clear()

    async def diagnostics(self):
        # Do not forward raw CLI diagnostics or credentials to the host.
        async for line in self.proc.stderr:
            if b'RESOURCE_EXHAUSTED' in line or b'HTTP 429' in line:
                self.event('错误','agy: RESOURCE_EXHAUSTED / HTTP 429')

    async def start(self,session_id=None):
        try:
            self.version = await capture(CLI+['--version'],self.cwd)
            self.proc = await aio.create_subprocess_exec(*CLI,'acp','--stdio',cwd=self.cwd,
                stdin=-1,stdout=-1,stderr=-1,limit=64*1024*1024,creationflags=FLAGS)
            self.reader = aio.create_task(self.listen())
            self.diag = aio.create_task(self.diagnostics())
            hello = await self.call('initialize',dict(protocolVersion=1,clientCapabilities={}))
            if hello.get('protocolVersion')!=1:
                raise RuntimeError('ACP 版本不兼容，请更新插件')
            if session_id:
                self.sid = session_id
                s = await self.call('session/load',dict(sessionId=session_id,cwd=self.cwd,mcpServers=[]),60)
            else:
                s = await self.call('session/new',dict(cwd=self.cwd,mcpServers=[]))
                self.sid = s['sessionId']
            self.options = s.get('configOptions',[])
            self.models = {x['modelId']:x['name'] for x in s['models']['availableModels']}
            self.selected = s['models']['currentModelId']
            if not self.models:
                raise RuntimeError('模型列表为空，请检查 agy 登录状态')
            self.status='就绪'
        except Exception as e:
            self.event('错误',repr(e))
            self.status='断开'
            await self.close()

    async def turn(self,model,text):
        try:
            await self.call('session/set_model',dict(sessionId=self.sid,modelId=model))
            self.selected=model
            self.event('你',text)
            self.event('指定模型',model)
            self.status='执行中'
            result=await self.call('session/prompt',dict(sessionId=self.sid,
                prompt=[dict(type='text',text=text)]),None)
            if result.get('stopReason')=='cancelled':
                self.permissions.clear()
            self.event('执行结果',result)
        except Exception as e:
            self.event('错误',str(e))
        finally:
            if self.status!='断开':
                self.status='就绪'

    def try_approve(self,key):
        if not self.auto_approve or self.closing or self.status!='执行中':
            return
        options = self.permissions[key][1].get('options',[])
        for kind in ('allow_once','allow_always'):
            for option in options:
                if option.get('kind')==kind and isinstance(option.get('optionId'),str):
                    self.answer(key,option['optionId'],kind)
                    return

    def answer(self,key,choice,automatic=None):
        i,p = self.permissions[key]
        if choice is None:
            outcome=dict(outcome='cancelled')
        else:
            if choice not in [o['optionId'] for o in p['options']]:
                raise ValueError('未知权限选项')
            outcome=dict(outcome='selected',optionId=choice)
        self.write(id=i,result=dict(outcome=outcome))
        del self.permissions[key]
        self.event('权限',dict(tool=p.get('toolCall'),outcome=outcome,automatic=automatic))

    async def close(self):
        self.closing=True
        if not self.proc:
            return
        if self.sid and not self.reader.done():
            try:
                for k in list(self.permissions):
                    self.answer(k,None)
                if self.status=='执行中':
                    self.write(method='session/cancel',params=dict(sessionId=self.sid))
                await self.call('session/close',dict(sessionId=self.sid),4)
            except Exception:
                pass
        self.proc.stdin.close()
        try:
            await aio.wait_for(self.proc.wait(),5)
        except TimeoutError:
            if self.proc.returncode is None:
                kill=await aio.create_subprocess_exec('taskkill','/PID',str(self.proc.pid),'/T','/F',
                    stdout=-3,stderr=-3,creationflags=FLAGS)
                await kill.wait()
        await aio.gather(self.reader,self.diag,return_exceptions=True)

    def snapshot(self,a):
        index=a.get('cursor',0) if a.get('key')==self.key else 0
        return dict(key=self.key,sessionId=self.sid,title=self.title,autoApprove=self.auto_approve,cwd=self.cwd,version=self.version,status=self.status,
            models=self.models,selected=self.selected,usage=self.usage,compact='compact' in self.commands,
            groups=next((x['options'] for x in getattr(self,'options',[]) if x['id']=='model'),[]),
            permissions={k:v[1] for k,v in self.permissions.items()},index=index,
            events=self.events[index:index+200])

session=None
approval_settings={}

async def history(s):
    if s.status not in ('就绪','执行中','正在取消','设置模型'):
        raise ValueError('请等待 CLI 连接完成后刷新历史')
    rows=[]
    cursor=None
    seen=set()
    while True:
        result=await s.call('session/list',dict(cursor=cursor) if cursor else {})
        rows.extend(result.get('sessions',[]))
        cursor=result.get('nextCursor')
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
    return sorted(rows,key=lambda x:x.get('updatedAt',''),reverse=True)

def require_idle(s):
    if s.status not in ('就绪','断开') or s.permissions:
        raise ValueError('请先停止当前任务并处理权限请求')

async def action(a):
    global session
    op=a.get('op','read')
    if session is None:
        if op!='read':
            raise ValueError('服务已重启，请重新打开面板')
        session=Session(os.environ.get("OASPACE", str(Path.home())))
        session.task=aio.create_task(session.start())
    s=session
    if op!='read' and a.get('key')!=s.key:
        raise ValueError('会话已变更，请刷新')
    if op=='history':
        return dict(history=await history(s),sessionId=s.sid,key=s.key)
    if op in ('load','delete'):
        require_idle(s)
        sid=a.get('sessionId','')
        if not isinstance(sid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',sid):
            raise ValueError('无效会话 ID')
        rows=await history(s)
        row=next((x for x in rows if x.get('sessionId')==sid),None)
        if not row:
            raise ValueError('历史会话已不存在，请刷新列表')
        if op=='delete' and a.get('confirmSessionId')!=sid:
            raise ValueError('删除操作需要确认对应会话')
        if op=='load' and sid==s.sid:
            return s.snapshot(a)
        if op=='load':
            cwd=Path(row.get('cwd') or s.cwd)
            if not cwd.is_absolute() or not cwd.is_dir():
                raise ValueError('历史工作目录不存在，请先恢复该目录：'+str(cwd))
            candidate=Session(cwd)
            candidate.auto_approve=approval_settings.get(sid,True)
            candidate.title=row.get('title') or '未命名对话'
            await candidate.start(sid)
            if candidate.status!='就绪':
                raise RuntimeError('加载失败，已保留当前会话：'+str(candidate.events[-1][1]))
            approval_settings[s.sid]=s.auto_approve
            session=candidate
            await s.close()
        else:
            if sid==s.sid:
                candidate=Session(s.cwd)
                await candidate.start()
                if candidate.status!='就绪':
                    raise RuntimeError('无法创建替代会话，已取消删除')
                session=candidate
                await s.close()
            try:
                await capture(CLI+['conversations','clean','--yes',sid],session.cwd,60)
            except Exception as e:
                session.event('错误','删除失败，原历史仍需重新检查：'+str(e))
            else:
                approval_settings.pop(sid,None)
        return session.snapshot(a)
    if op=='approval':
        if not isinstance(a.get('autoApprove'),bool):
            raise ValueError('审批设置无效')
        s.auto_approve=a['autoApprove']
        approval_settings[s.sid]=s.auto_approve
        for request in list(s.permissions):
            s.try_approve(request)
    elif op=='answer':
        s.answer(a['request'],a.get('choice'))
    elif op=='stop' and s.status=='执行中':
        s.write(method='session/cancel',params=dict(sessionId=s.sid))
        for request in list(s.permissions):
            s.answer(request,None)
        s.status='正在取消'
    elif op=='pick':
        paths=await capture([sys.executable,'-I','-B','-c',DIALOG,a['type'],s.cwd],s.cwd,None)
        return dict(paths=list(filter(bool,json.loads(paths))))
    elif op=='reset':
        require_idle(s)
        cwd=Path(a['cwd'])
        if not cwd.is_absolute() or not cwd.is_dir():
            raise ValueError('工作目录无效 '+str(cwd))
        approval_settings[s.sid]=s.auto_approve
        await s.close()
        session=Session(cwd)
        session.task=aio.create_task(session.start())
    elif op in ('send','compact','refresh'):
        if s.status!='就绪' or s.permissions:
            raise ValueError('当前会话尚未就绪')
        if op=='refresh':
            s.models={}
            rows=await capture(CLI+['models'],s.cwd)
            models=dict(line.split('\t',1) for line in rows.splitlines() if '\t' in line)
            if not models:
                raise ValueError('无法解析 agy models，请检查登录或更新插件')
            s.models=models
        else:
            if a['model'] not in s.models:
                raise ValueError('请选择可用的模型和强度')
            if op=='compact' and 'compact' not in s.commands:
                raise ValueError('CLI 未声明 /compact')
            text='/compact' if op=='compact' else a['text']
            if not isinstance(text,str) or not text.strip():
                raise ValueError('消息为空')
            s.status='设置模型'
            s.task=aio.create_task(s.turn(a['model'],text))
    return session.snapshot(a)

ICON_FILE = Path(__file__).with_name("assets") / "guaiac.png"
ICONS = [{
    "src": "data:image/png;base64," + b64encode(ICON_FILE.read_bytes()).decode("ascii"),
    "mimeType": "image/png",
    "sizes": ["64x64"],
}] if ICON_FILE.is_file() else []


def tool(name,entry=False):
    meta={'ui':{'resourceUri':URI,'visibility':['app']},'ui/resourceUri':URI}
    if entry:
        meta['openai/ui']={'entrypoints':[{'type':'global'}]}
    props={k:{'type':'string'} for k in 'op key text model cwd request choice type sessionId confirmSessionId'.split()}
    props['autoApprove']={'type':'boolean'}
    props['cursor']={'type':'integer','minimum':0}
    result = dict(name=name,title='绿檀 · Antigravity',description='Antigravity CLI 本机会话',
        inputSchema=dict(type='object',properties={} if entry else props,additionalProperties=False),
        _meta=meta,annotations=dict(readOnlyHint=entry,destructiveHint=not entry,openWorldHint=True))
    if entry and ICONS:
        result["icons"] = ICONS
    return result

async def rpc(m):
    method=m['method']
    p=m.get('params',{})
    if method=='initialize':
        return dict(protocolVersion=p['protocolVersion'],capabilities=dict(tools={},resources={}),
                    serverInfo=dict(name='Guaiac',version='0.1.0',icons=ICONS))
    if method=='ping': return {}
    if method=='tools/list': return dict(tools=[tool('Guaiac_open',True),tool('Guaiac_panel')])
    res=dict(uri=URI,name='绿檀 · Antigravity',mimeType=MIME)
    if method=='resources/list': return dict(resources=[res])
    if method=='resources/templates/list': return dict(resourceTemplates=[])
    if method=='resources/read' and p['uri']==URI:
        return dict(contents=[dict(res,text=PANEL.read_text('utf8'))])
    if method=='tools/call' and p['name'] in ('Guaiac_open','Guaiac_panel'):
        try:
            data=await action({} if p['name']=='Guaiac_open' else p.get('arguments',{}))
        except Exception as e:
            data=dict(error=str(e))
        return dict(content=[],structuredContent=data)
    raise ValueError('未知方法')

async def main():
    try:
        while line:=await aio.to_thread(sys.stdin.readline):
            m={}
            try:
                m=json.loads(line)
                if 'id' not in m: continue
                reply=dict(result=await rpc(m))
            except Exception as e:
                reply=dict(error=dict(code=-32603,message=str(e)))
            print(json.dumps(dict(jsonrpc='2.0',id=m.get('id'),**reply)),flush=True)
    finally:
        if session:
            if session.status=='初始化':
                await aio.gather(session.task,return_exceptions=True)
            await session.close()

if __name__=='__main__':
    aio.run(main())


