"""Bounded, physically paced producer handoff; virtual journal time stays separate."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'exp004-09-06a'))
from concurrent_ingress import Offer,MAX_PRODUCERS,HANDOFF_ITEMS,TIMEOUT,sha
from queue import Queue
from threading import Barrier,get_ident
from time import monotonic_ns,sleep

TICK_NS=100_000_000
ARRIVAL_SPAN_NS=60_000_000
ARRIVAL_OFFSET_NS=5_000_000
LATE_NS=20_000_000

def wait_until(deadline):
    while True:
        remaining=deadline-monotonic_ns()
        if remaining<=0:return
        sleep(remaining/1_000_000_000)

def due_offset(slot,n):
    return ARRIVAL_OFFSET_NS+slot*ARRIVAL_SPAN_NS//n

def paced_burst(owner,pool,packets,end,tick,origin,due_tick,*,timeout=TIMEOUT):
    """Independent scheduled producer tasks, each with one outstanding message.
    If an outer handoff fails, abort rather than fabricate an admission receipt.
    """
    n=len(packets)
    if not 1<=n<=MAX_PRODUCERS:raise ValueError('producer_bound')
    q=Queue(maxsize=HANDOFF_ITEMS);gate=Barrier(n+1,timeout=timeout)
    offers=[Offer(i,p) for i,p in enumerate(packets)]
    def send(o):
        o.thread=get_ident();gate.wait()
        wait_until(origin+due_tick+due_offset(o.slot,n))
        o.offered_ns=monotonic_ns()-origin
        q.put(o,timeout=timeout)
        if not o.ready.wait(timeout) or o.receipt is None:raise RuntimeError('unconfirmed_handoff')
        o.ack_ns=monotonic_ns()-origin
    futures=[pool.submit(send,o) for o in offers];ordered=[]
    try:
        gate.wait()
        for _ in offers:
            o=q.get(timeout=timeout);o.taken_ns=monotonic_ns()-origin
            source,epoch,raw=o.packet
            o.commit_start_ns=monotonic_ns()-origin
            o.receipt=owner.offer(source,end,raw,epoch=epoch,request_id=owner.seq+1)
            o.commit_end_ns=monotonic_ns()-origin;ordered.append(o);o.ready.set()
        for f in futures:f.result(timeout=timeout)
    finally:
        gate.abort()
        for o in offers:o.ready.set()
    if len({o.thread for o in offers})!=n:raise RuntimeError('producer_overlap_not_proven')
    return [dict(slot=o.slot,tick=tick,source=o.packet[0],payload_sha256=sha(o.packet[2]),receipt=o.receipt,
        due_ns=due_tick+due_offset(o.slot,n),offered_ns=o.offered_ns,taken_ns=o.taken_ns,
        commit_start_ns=o.commit_start_ns,commit_end_ns=o.commit_end_ns,ack_ns=o.ack_ns) for o in ordered]
