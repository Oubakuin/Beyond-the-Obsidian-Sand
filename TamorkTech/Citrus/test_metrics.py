import unittest,datetime,json,tempfile,pathlib
import metrics,server
from unittest.mock import patch
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory()
  self.addCleanup(self.tmp.cleanup)
  self.root=pathlib.Path(self.tmp.name)
  self.dir=self.root/'a/b/c'
  self.dir.mkdir(parents=True)
  self.p=self.dir/('rollout-'+'1'*36+'.jsonl')
 def emit(self,k,**fields):
  with self.p.open('a') as f:
   print(json.dumps(dict(timestamp='2026-12-12T12:00:00Z',type='event_msg',payload=dict(type=k,**fields))),file=f)
 def usage(self,n=1000):
  self.emit('token_count',info=dict(total_token_usage=dict(total_tokens=n),last_token_usage=dict(input_tokens=900,cached_input_tokens=810,output_tokens=100,reasoning_output_tokens=10,total_tokens=1000)))
 def test_usage(self):
  self.emit('task_started',turn_id='a',model_context_window=2000)
  self.emit('turn_context',model='x')
  self.usage();self.usage()
  self.emit('task_complete',duration_ms=4500,time_to_first_token_ms=500)
  self.emit('compacted')
  rows,_,marks=metrics.parse(self.p)
  self.assertEqual(len(rows),1)
  self.assertEqual([rows[0][k] for k in 'moswul'],['x',100,25,2000,1000,500])
  self.assertEqual(len(marks),1)
 def test_branch(self):
  self.emit('task_started',turn_id='a')
  self.usage()
  (self.dir/('rollout-'+'2'*36+'.jsonl')).write_bytes(self.p.read_bytes())
  with patch.object(metrics,'ROOT',self.root),patch.object(metrics,'HOME',self.root):
   reader=metrics.Reader()
   self.assertEqual(len(reader.read()['rows']),1)
   self.usage(2000)
   self.assertEqual(len(reader.read()['rows']),2)
 def test_short(self):
  self.usage()
  self.emit('task_complete',duration_ms=900,time_to_first_token_ms=100)
  self.assertIsNone(metrics.parse(self.p)[0][0]['s'])
 def test_catalog(self):
  tools=server.rpc(dict(method='tools/list'))['tools']
  self.assertEqual([t['title'] for t in tools if 'openai/ui' in t['_meta']],['紫柚 · 监控阀'])
  self.assertEqual(tools[0]['_meta']['openai/ui']['entrypoints'],[{'type':'global'}])
if __name__=='__main__':unittest.main()
