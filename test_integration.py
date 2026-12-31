"""End-to-end call sequence over loopback HTTP. No real model or credentials."""
import json
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

import model_adapter
import taskproof
from test_model_adapter import reply


class SimulatedClient(unittest.TestCase):
    def test_whole_model_path_no_approval_over_http(self):
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append(data)
                tool=["run_tests","inspect_source","propose_boundary_fix"][len(requests)-1]
                payload=json.dumps(reply(tool)).encode()
                self.send_response(200)
                self.send_header("Content-Length",str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
        with ThreadingHTTPServer(("127.0.0.1",0),Handler) as srv, tempfile.TemporaryDirectory() as td:
            thread=threading.Thread(target=srv.serve_forever,args=(0.02,),daemon=True)
            thread.start()
            store=taskproof.Store(td)
            try:
                config={"TASKPROOF_ENDPOINT":f"http://127.0.0.1:{srv.server_port}/v1/chat/completions",
                        "TASKPROOF_MODEL":"mock"}
                with patch.object(model_adapter,"environ",config):
                    s=taskproof.proceed(store,store.create("mock","model"))
                    self.assertEqual(s["status"],"awaiting_approval")
                    self.assertFalse(s["approved"])
                    self.assertIsNone(s["after"])
                    self.assertEqual(len(requests),3)
                    for r in requests:
                        self.assertTrue(all(t["function"]["name"] not in ("approve","shell") for t in r["tools"]))
                    self.assertEqual(json.loads(requests[-1]["messages"][1]["content"])["before"]["exit_code"],1)
                    taskproof.decide(store,store.load("mock"),True)
                    self.assertEqual(store.load("mock")["status"],"passed")
                    self.assertEqual(len(requests),3)
            finally:
                store.close()
                srv.shutdown()
                thread.join(5)

if __name__=="__main__":
    unittest.main()
