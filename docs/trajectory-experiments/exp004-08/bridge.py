"""Loopback experimental integration; previous metric host reused, core untouched."""
import sys,json
from pathlib import Path
from http.server import HTTPServer
ROOT=Path(__file__).resolve().parent
PREV=next(p for p in (ROOT.parent/'exp004-07',ROOT.parent/'trajectory_sdk_exp004_07') if p.is_dir())
sys.path.insert(0,str(PREV))
from host import Handler as MetricsHandler,config
from adapter import MAX_BYTES
from arkhe_trajectory import DurableTemporalSession
from correlation import ContextStore,Conflict,Capacity,decode
def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError('duplicate JSON field')
        d[k]=v
    return d
class Handler(MetricsHandler):
    def do_POST(self):
        if self.path not in ('/v1/logs','/v1/traces'):return super().do_POST()
        if self.headers.get('Content-Type')!='application/json' or self.headers.get('Content-Encoding') not in (None,'identity') or self.headers.get('Transfer-Encoding'):return self.answer(415)
        try:
            raw=self.headers.get('Content-Length','')
            if not raw.isascii() or not raw.isdigit() or len(raw)>7:return self.answer(400)
            size=int(raw)
            if not 0<size<=MAX_BYTES:return self.answer(413)
            body=self.rfile.read(size)
            if len(body)!=size:return self.answer(400)
            self.server.context.append(decode(self.path,json.loads(body,object_pairs_hook=unique)))
        except Capacity:return self.answer(503)
        except Conflict:return self.answer(409)
        except (ValueError,TypeError,KeyError,OverflowError,RecursionError):return self.answer(400)
        return self.answer(200)
def serve(metrics_path,context_path,limit):
    cfg,policy=config();clock=[None]
    with DurableTemporalSession(cfg,policy,metrics_path,clock=lambda:clock[0]) as session:
        clock[0]=session._last_receipt
        context=ContextStore(context_path,limit)
        try:
            with HTTPServer(('127.0.0.1',0),Handler) as h:
                h.session=session;h.cfg=cfg;h.clock=clock;h.context=context
                print(h.server_address[1],flush=True);h.serve_forever()
        finally:context.close()
if __name__=='__main__':serve(sys.argv[1],sys.argv[2],int(sys.argv[3]))
