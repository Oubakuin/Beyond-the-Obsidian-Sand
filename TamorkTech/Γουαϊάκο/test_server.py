import asyncio
import unittest
import json
import server as app

class ChatTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s=app.Session('.')
        self.s.sid='a'
        self.s.status='就绪'
        self.s.models={'full-id':'Model (High)'}
        self.sent=[]
        self.s.write=lambda **m:self.sent.append(m)
        app.session=self.s

    def tearDown(self):
        app.session=None

    async def test_entry(self):
        tools=(await app.rpc({'method':'tools/list'}))['tools']
        self.assertEqual(tools[0]['_meta']['openai/ui']['entrypoints'],[{'type':'global'}])
        self.assertEqual(tools[1]['_meta']['ui']['visibility'],['app'])
        panel=await app.rpc(dict(method='resources/read',params={'uri':app.URI}))
        self.assertIn('ui/initialize',panel['contents'][0]['text'])

    async def test_exact(self):
        msg='  换行\r\n "$HOME" & whoami; \n '
        async def call(method,params,*args):
            self.sent.append((method,params))
            return {}
        self.s.call=call
        await self.s.turn('full-id',msg)
        self.assertEqual(self.sent[0][1]['modelId'],'full-id')
        self.assertEqual(self.sent[1][1]['prompt'],[{'type':'text','text':msg}])
        self.assertEqual(self.sent[1][1]['sessionId'],'a')

    async def test_no_fallback(self):
        async def error(*args):
            self.sent.append(args)
            raise RuntimeError('invalid model')
        self.s.call=error
        await self.s.turn('missing','x')
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.s.events,[['错误','invalid model']])

    async def test_replay(self):
        for i in range(230):
            self.s.receive(dict(method='session/update',params=dict(sessionId='a',
                update=dict(sessionUpdate='agent_message_chunk',content=dict(type='text',text=str(i))))))
        self.assertEqual(len(self.s.snapshot({})['events']),200)
        self.assertEqual(len(self.s.snapshot(dict(key=self.s.key,cursor=200))['events']),30)
        self.assertEqual(self.s.snapshot(dict(key='old',cursor=200))['index'],0)

    async def test_permission_and_stop(self):
        self.s.receive(dict(method='session/request_permission',id=7,params=dict(sessionId='a',
            options=[dict(optionId='deny')],toolCall=dict(title='edit'))))
        self.assertFalse(self.sent)
        with self.assertRaises(ValueError):self.s.answer('7','unknown')
        self.s.answer('7','deny')
        self.assertEqual(self.sent[0]['result']['outcome']['optionId'],'deny')
        self.s.status='执行中'
        await app.action(dict(op='stop',key=self.s.key))
        self.assertEqual(self.sent[-1],dict(method='session/cancel',params=dict(sessionId='a')))

    async def test_auto_approval(self):
        self.s.status='执行中'
        def request(i,kinds):
            self.s.receive(dict(method='session/request_permission',id=i,params=dict(sessionId='a',
                options=[dict(kind=k,optionId=str(j)) for j,k in enumerate(kinds)])))
        request(1,['reject_once','allow_always','allow_once'])
        self.assertEqual(self.sent[-1]['result']['outcome']['optionId'],'2')
        self.assertEqual(self.s.events[-1][1]['automatic'],'allow_once')
        async def toggle(enabled):
            return await app.action(dict(op='approval',key=self.s.key,autoApprove=enabled))
        self.assertFalse((await toggle(False))['autoApprove'])
        request(2,['allow_always'])
        request(3,['reject_once'])
        self.assertEqual(len(self.sent),1)
        self.assertEqual(list((await toggle(True))['permissions']),['3'])
        self.assertEqual(self.sent[-1]['id'],2)
        await app.action(dict(op='stop',key=self.s.key))
        request(4,['allow_once'])
        self.assertEqual(self.sent[-1]['result']['outcome']['outcome'],'cancelled')
        self.assertTrue(app.Session('.').auto_approve)

    async def test_guard(self):
        for args in [dict(op='send',model='other'),dict(op='compact',model='full-id')]:
            with self.assertRaises(ValueError):await app.action(dict(key=self.s.key,**args))
        with self.assertRaises(ValueError):await app.action(dict(key='stale',op='reset'))
        self.assertFalse(self.sent)

if __name__=='__main__':
    unittest.main()
