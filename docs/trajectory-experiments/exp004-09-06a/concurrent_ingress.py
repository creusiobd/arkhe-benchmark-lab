"""Real concurrent producer threads, bounded handoff, one SQLite owner.

Virtual journal ticks are deliberately NOT wall-clock deadlines.
A failed handoff invalidates the entire experiment; it is not a healthy seal.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass,field
from queue import Queue
from threading import Barrier,Event,get_ident
from time import monotonic_ns
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'exp004-09-05a'))
from durable_admission import DurableAdmission,canonical,sha,HEALTHY

MAX_PRODUCERS=8
HANDOFF_ITEMS=2
TIMEOUT=30

@dataclass
class Offer:
    slot:int
    packet:tuple
    ready:Event=field(default_factory=Event)
    offered_ns:int=0
    taken_ns:int=0
    commit_start_ns:int=0
    commit_end_ns:int=0
    ack_ns:int=0
    thread:int=0
    receipt:dict|None=None

def burst(owner,pool,packets,end,tick,origin):
    """Every producer has one in-flight packet; only owner invokes journal methods."""
    n=len(packets)
    if not 1<=n<=MAX_PRODUCERS:raise ValueError('producer_bound')
    queue=Queue(maxsize=HANDOFF_ITEMS);gate=Barrier(n+1,timeout=TIMEOUT)
    offers=[Offer(i,p) for i,p in enumerate(packets)]
    def send(o):
        o.thread=get_ident()
        gate.wait()
        o.offered_ns=monotonic_ns()-origin
        queue.put(o,timeout=TIMEOUT)
        if not o.ready.wait(TIMEOUT) or o.receipt is None:raise RuntimeError('unconfirmed_handoff')
        o.ack_ns=monotonic_ns()-origin
    futures=[pool.submit(send,o) for o in offers]
    ordered=[]
    try:
        gate.wait()
        for _ in offers:
            o=queue.get(timeout=TIMEOUT)
            o.taken_ns=monotonic_ns()-origin
            source,epoch,raw=o.packet
            o.commit_start_ns=monotonic_ns()-origin
            o.receipt=owner.offer(source,end,raw,epoch=epoch,request_id=owner.seq+1)
            o.commit_end_ns=monotonic_ns()-origin
            ordered.append(o);o.ready.set()
        for f in futures:f.result(timeout=TIMEOUT)
    finally:
        gate.abort()
        # If the coordinator failed, release waiters without fabricating receipts.
        for o in offers:o.ready.set()
    if len({o.thread for o in offers})!=n:raise RuntimeError('producer_overlap_not_proven')
    return [dict(slot=o.slot,tick=tick,source=o.packet[0],payload_sha256=sha(o.packet[2]),receipt=o.receipt,
                 offered_ns=o.offered_ns,taken_ns=o.taken_ns,commit_start_ns=o.commit_start_ns,
                 commit_end_ns=o.commit_end_ns,ack_ns=o.ack_ns) for o in ordered]
