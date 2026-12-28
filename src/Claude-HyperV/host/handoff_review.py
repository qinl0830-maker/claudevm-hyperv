"""Inspect new sync inputs in memory before the verified copy publishes any bytes."""
import hashlib
import io
import os
import stat
import sys
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0,str(Path(__file__).absolute().parent))
from handoff import LIMIT, barred, local, plain

BUDGET = 256 * 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError("review")


def bundle(data,budget):
    header,pack = data.split(b"\n\n",1)
    require(header.startswith(b"# v2 git bundle\n") and plain(header,"header.md"))
    require(pack[:8]==b"PACK\0\0\0\2" and hashlib.sha1(pack[:-20]).digest()==pack[-20:])
    stream = io.BytesIO(pack)
    stream.seek(8)
    count = int.from_bytes(stream.read(4),"big")
    require(0<count<=100000)
    offsets,ids,named = {},{},{}
    for _ in range(count):
        start = stream.tell()
        byte = stream.read(1)[0];kind=(byte>>4)&7;size=byte&15;shift=4
        while byte&128:
            byte=stream.read(1)[0];size|=(byte&127)<<shift;shift+=7
            require(shift<=39)
        require(size<=LIMIT)
        base=None
        if kind==6:
            byte=stream.read(1)[0];distance=byte&127
            while byte&128:
                byte=stream.read(1)[0];distance=((distance+1)<<7)+(byte&127)
                require(distance<=start)
            base=offsets[start-distance]
        if kind==7:
            base=ids[stream.read(20)]
        decoder=zlib.decompressobj();raw=bytearray()
        while not decoder.eof:
            chunk=stream.read(65536);require(chunk)
            raw.extend(decoder.decompress(chunk,size+1-len(raw)))
            require(len(raw)<=size)
        stream.seek(-len(decoder.unused_data),1)
        require(len(raw)==size)
        if base:
            kind,original=base
            delta=io.BytesIO(raw)
            def number():
                value=0
                for shift in range(0,35,7):
                    octet=delta.read(1)[0];value|=(octet&127)<<shift
                    if not octet&128:
                        return value
                raise ValueError("delta")
            require(number()==len(original));length=number();require(length<=LIMIT)
            raw=bytearray()
            while len(raw)<length:
                code=delta.read(1)[0];require(code)
                if code&128:
                    begin=sum(delta.read(1)[0]<<(8*idx) for idx in range(4) if code&(1<<idx))
                    span=sum(delta.read(1)[0]<<(8*idx) for idx in range(3) if code&(16<<idx)) or 65536
                    require(begin+span<=len(original) and len(raw)+span<=length)
                    raw.extend(original[begin:begin+span])
                else:
                    literal=delta.read(code);require(len(literal)==code);raw.extend(literal)
            require(len(raw)==length and not delta.read(1))
        budget[0]-=len(raw);require(budget[0]>=0 and kind in (1,2,3))
        if kind==2:
            pos=0
            while pos<len(raw):
                stop=raw.index(0,pos)
                mode,name=raw[pos:stop].split(b" ",1)
                require(mode in (b"40000",b"100644",b"100755") and not barred(name.decode(),mode==b"40000"))
                named.setdefault(bytes(raw[stop+1:stop+21]),set()).add(name.decode())
                pos=stop+21
            require(pos==len(raw))
        elif kind==1:
            require(plain(raw,"commit.md"))
        label={1:b"commit",2:b"tree",3:b"blob"}[kind]
        digest=hashlib.sha1(label+b" "+str(len(raw)).encode()+b"\0"+raw).digest()
        offsets[start]=ids[digest]=(kind,raw)
    # What a file is called says how its text is to be read, and the names may come after the contents.
    for digest,(kind,raw) in ids.items():
        require(kind!=3 or all(plain(raw,name) for name in named.get(digest,[""])))
    require(stream.tell()==len(pack)-20)


def review(name,data,budget,depth=0):
    require(depth<=5 and not barred(name))
    budget[0]-=len(data);require(budget[0]>=0)
    if name.lower().endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            require(len(archive.infolist())<=100000 and data.startswith((b"PK\x03\x04",b"PK\x05\x06")))
            require(not archive.comment and data[-22:-18]==b"PK\x05\x06")
            for entry in archive.infolist():
                parts=entry.filename.rstrip("/").split("/")
                require(not any(barred(part,True) for part in parts[:-1]) and not barred(parts[-1],entry.is_dir()) and not entry.comment and
                        not stat.S_ISLNK(entry.external_attr>>16) and not entry.flag_bits&1)
                if not entry.is_dir():
                    require(entry.file_size<=min(BUDGET,budget[0]))
                    review(parts[-1],archive.read(entry),budget,depth+1)
    elif name.lower().endswith(".bundle"):
        bundle(data,budget)
    else:
        require(len(data)<=LIMIT and plain(data,name))


def main():
    path=local(os.environ["CVM_REVIEW_FILE"])
    require(not barred(path.name,path.is_dir()))
    if path.is_dir():
        return
    require(path.stat().st_size<=BUDGET)
    with path.open("rb") as stream:
        review(path.name,stream.read(BUDGET+1),[BUDGET])


if __name__=="__main__":
    try:
        main()
    except Exception:
        sys.exit(1)
