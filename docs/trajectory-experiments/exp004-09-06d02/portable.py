"""Versioned portable replay checkpoint; no native SDK serialization."""
import gzip,io,json,os,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'exp004-09-06d'))
from lifecycle import Lifecycle,canonical,sha,snapshot,anchor_valid,require
from durable_watermark import MAX_COMMANDS

MAX_BYTES=32*1024*1024
SCHEMA=1

def read_package(path,pin):
    require(type(pin) is str and len(pin)==64 and all(c in '0123456789abcdef' for c in pin),'checkpoint_pin')
    with Path(path).open('rb') as f:compressed=f.read(MAX_BYTES+1)
    require(len(compressed)<=MAX_BYTES and sha(compressed)==pin,'checkpoint_digest_or_size')
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as f:raw=f.read(MAX_BYTES+1)
    require(len(raw)<=MAX_BYTES,'checkpoint_expanded_size')
    obj=json.loads(raw)
    require(canonical(obj)==raw,'checkpoint_encoding')
    require(type(obj) is dict and set(obj)=={'schema','windows','binding','anchor','state','entries'},'checkpoint_fields')
    require(type(obj['schema']) is int and obj['schema']==SCHEMA,'checkpoint_schema')
    require(type(obj['windows']) is int and obj['windows']==16,'checkpoint_window_contract')
    require(anchor_valid(obj['anchor']) and type(obj['entries']) is list and 1<=len(obj['entries'])<=MAX_COMMANDS
            and len(obj['entries'])==obj['anchor'][0],'checkpoint_sequence')
    return obj

def export(owner,path):
    path=Path(path);require(not path.exists(),'checkpoint_exists')
    anchor=owner.anchor();entries=owner.evidence()
    require(len(entries)==anchor[0] and entries and entries[-1]['digest']==anchor[1],'checkpoint_uncommitted')
    obj=dict(schema=SCHEMA,windows=owner.j.windows,binding=owner.binding,anchor=list(anchor),
             state=snapshot(owner.j),entries=entries)
    require(obj['windows']==16,'checkpoint_window_contract')
    raw=canonical(obj);require(len(raw)<=MAX_BYTES,'checkpoint_expanded_size')
    data=gzip.compress(raw,mtime=0);require(len(data)<=MAX_BYTES,'checkpoint_compressed_size')
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.checkpoint-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        require(not path.exists(),'checkpoint_exists');os.replace(tmp,path)
    finally:
        if Path(tmp).exists():Path(tmp).unlink()
    return dict(pin=sha(data),raw_bytes=len(raw),compressed_bytes=len(data),anchor=list(anchor))

def restore(path,pin,destination):
    obj=read_package(path,pin);dest=Path(destination)
    require(not dest.exists(),'restore_destination_exists');dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.restore-',dir=dest.parent) as stage:
        fresh=Path(stage)/'state'
        with Lifecycle(fresh,windows=obj['windows']) as owner:
            require(owner.binding==obj['binding'],'checkpoint_binding')
            for seq,e in enumerate(obj['entries'],1):
                require(type(e) is dict and set(e)=={'seq','segment','command','receipt','checkpoint','digest'} and e['seq']==seq,'checkpoint_entry')
                require(owner.submit(e['command'])==e['receipt'],'checkpoint_receipt_divergence')
            require(owner.evidence()==obj['entries'] and list(owner.anchor())==obj['anchor']
                    and snapshot(owner.j)==obj['state'],'checkpoint_state_divergence')
        with Lifecycle(fresh,expected_anchor=obj['anchor'],windows=obj['windows']) as owner:
            require(snapshot(owner.j)==obj['state'],'checkpoint_reopen_divergence')
        require(not dest.exists(),'restore_destination_exists')
        os.rename(fresh,dest)
    return tuple(obj['anchor'])
