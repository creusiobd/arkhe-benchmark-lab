"""Single-owner loopback host, deliberately virtual-clock lab, not production."""
import json,sys,threading
from http.server import HTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from datetime import datetime,timezone
from arkhe_trajectory import JourneyConfig,TemporalPolicy,DurableTemporalSession
from arkhe_trajectory.errors import EventRejectedError
from arkhe_trajectory.journal import JournalError
from adapter import parse,event,MAX_BYTES
ROOT=Path(__file__).resolve().parent
def config():
    return (JourneyConfig.from_dict(json.loads((ROOT/'cards-channel-present.json').read_text())),TemporalPolicy.from_dict(json.loads((ROOT/'cards-temporal-policy.json').read_text())))
class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def answer(self,code,body=b'{}'):
        self.send_response(code);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def setup(self):
        self.request.settimeout(5);super().setup()
    def do_POST(self):
        if self.path!='/v1/metrics':return self.answer(404)
        if self.headers.get('Content-Type')!='application/json' or self.headers.get('Content-Encoding') not in (None,'identity') or self.headers.get('Transfer-Encoding'):return self.answer(415)
        try:
            raw=self.headers.get('Content-Length','')
            if not raw.isascii() or not raw.isdigit() or len(raw)>7:return self.answer(400)
            length=int(raw)
            if not 0<length<=MAX_BYTES:return self.answer(413)
            body=self.rfile.read(length)
            if len(body)!=length:return self.answer(400)
            def unique(pairs):
                d={}
                for k,v in pairs:
                    if k in d:raise ValueError('duplicate JSON field')
                    d[k]=v
                return d
            ch,t,m=parse(json.loads(body,object_pairs_hook=unique))
            if self.server.clock[0] is not None and t<self.server.clock[0]:return self.answer(400)
            self.server.clock[0]=t
            self.server.session.ingest_temporal(event(self.server.cfg,ch,t,m,t))
        except JournalError:return self.answer(503)  # JournalError subclasses ValueError
        except (ValueError,TypeError,KeyError,OverflowError,RecursionError,EventRejectedError):return self.answer(400)
        return self.answer(200)
def serve(path,max_rows=100000):
    cfg,policy=config();clock=[None]
    with DurableTemporalSession(cfg,policy,path,clock=lambda:clock[0],max_rows=max_rows) as session:
        clock[0]=session._last_receipt
        with HTTPServer(('127.0.0.1',0),Handler) as server:
            server.session=session;server.cfg=cfg;server.clock=clock
            print(server.server_address[1],flush=True)
            # Parent controls lifecycle through process termination; SQLite commit
            # is synchronous before ACK. This is not an energy-loss simulation.
            server.serve_forever()
if __name__=='__main__':serve(sys.argv[1],int(sys.argv[2]) if len(sys.argv)>2 else 100000)
