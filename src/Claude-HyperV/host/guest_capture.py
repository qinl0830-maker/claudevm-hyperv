"""Copy a stopped tcpdump capture over COM1 and verify classic PCAP record boundaries."""
import base64
import binascii
import struct


def complete(stream):
    stream.seek(0)
    header=stream.read(24)
    magic={b"\xd4\xc3\xb2\xa1":"<",b"\xa1\xb2\xc3\xd4":">",
           b"\x4d\x3c\xb2\xa1":"<",b"\xa1\xb2\x3c\x4d":">"}
    if len(header)!=24 or header[:4] not in magic:
        raise ValueError("guest PCAP header invalid")
    endian=magic[header[:4]]
    major,minor,_,_,snap,link=struct.unpack(endian+"HHIIII",header[4:])
    if (major,minor,link)!=(2,4,1) or not 64<=snap<=16*1024**2:
        raise ValueError("guest PCAP format invalid")
    count=0
    while row:=stream.read(16):
        if len(row)!=16:
            raise ValueError(f"guest PCAP truncated after {count} frames")
        captured,wire=struct.unpack_from(endian+"II",row,8)
        if not 0<captured<=min(snap,wire) or len(stream.read(captured))!=captured:
            raise ValueError(f"guest PCAP damaged after {count} frames")
        count+=1
    return count


def copy_stopped(stream, read):
    offset=0
    while True:
        previous=None
        for _ in range(4):
            try:
                block=base64.b64decode(read(offset),validate=True)
            except (TimeoutError,RuntimeError,binascii.Error):
                previous=None
                continue
            if len(block)>12288:
                raise RuntimeError("unexpected serial capture block size")
            if block==previous:
                break
            previous=block
        else:
            raise RuntimeError(f"serial capture did not repeat at offset {offset}")
        if not block:
            return
        stream.write(block)
        offset+=len(block)
        if offset>67108864:
            raise RuntimeError("guest capture exceeded export limit")
