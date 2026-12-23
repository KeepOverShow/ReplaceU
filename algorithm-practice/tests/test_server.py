import io, json, pathlib, sys, unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import server

class FakeProcess:
    def __init__(self,cmd,**kw): self.cmd=cmd;self.stdout=io.BytesIO(b'PASS\n')
    def wait(self,timeout=None): return 0
    def kill(self): pass

class PracticeTests(unittest.TestCase):
    def test_catalog_and_fixtures(self):
        self.assertEqual(len(server.CATALOG),100)
        self.assertEqual(len({p['id'] for p in server.CATALOG}),100)
        self.assertTrue(set(server.READY).issubset({p['id'] for p in server.CATALOG}))
        for item in server.READY.values():
            for key in ('description','signature','template','go_test','example'):
                self.assertTrue(item.get(key), (item['id'],key))

    def test_hash_lessons_include_foldable_answers(self):
        ids={1,3,49,128,438,560,76,437,347,146}
        for pid in ids:
            item=server.READY[pid]
            for key in ('thought','solution_code','analysis'):
                self.assertTrue(item.get(key), (pid,key))
        page=(server.ROOT/'static/index.html').read_text()
        self.assertIn('id="thought-panel"',page)
        self.assertIn('id="analysis-panel"',page)
        self.assertIn("$('#thought-panel').open=false",page)
        self.assertIn("$('#analysis-panel').open=false",page)

    def test_runner_enforces_container_isolation(self):
        calls=[]
        def create(cmd,**kw):calls.append(cmd);return FakeProcess(cmd,**kw)
        with patch.object(server.subprocess,'Popen',side_effect=create),patch.object(server.subprocess,'run'):
            result=server.run_go(1,'package main\n')
        self.assertEqual(result['status'],'passed')
        cmd=calls[0]
        for expected in ('--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','64','--user','65534:65534'):
            self.assertIn(expected,cmd)
        self.assertIn('GOPROXY=off',cmd)
        self.assertNotIn('/var/run/docker.sock',' '.join(cmd))

    def test_missing_docker_fails_closed(self):
        with patch.object(server.subprocess,'Popen',side_effect=FileNotFoundError),patch.object(server.subprocess,'run',side_effect=FileNotFoundError):
            self.assertEqual(server.run_go(1,'package main')['status'],'unavailable')

if __name__=='__main__':unittest.main()
