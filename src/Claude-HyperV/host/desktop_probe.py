"""Check the local Hyper-V RDP negotiation without sending login credentials."""
import socket
import struct
import sys
import uuid
from pathlib import Path


def confirm(data):
    if len(data) not in (11, 19) or data[:2] != b"\x03\x00" or int.from_bytes(data[2:4],"big") != len(data):
        return False
    if data[4] != len(data)-5 or data[5] != 0xd0:
        return False
    return len(data) == 11 or (data[11] == 2 and data[13:] == bytes.fromhex("08 00 00 00 00 00"))


def probe():
    vm = uuid.UUID((Path(__file__).resolve().parents[1]/"state/WS.id").read_text().strip())
    with socket.socket(socket.AF_HYPERV, socket.SOCK_STREAM, socket.HV_PROTOCOL_RAW) as conn:
        conn.settimeout(8)
        conn.connect((str(vm), "00000d3d-facb-11e6-bd58-64006a7986d3"))
        conn.sendall(bytes.fromhex("03 00 00 13 0e e0 00 00 00 00 00 01 00 08 00 0b 00 00 00"))
        with conn.makefile("rb") as src:
            header = src.read(4)
            if len(header) != 4:
                return False
            length = struct.unpack(">H", header[2:])[0]
            return length in (11,19) and confirm(header+src.read(length-4))


if __name__ == "__main__":
    try:
        ok = probe()
    except OSError as exc:
        print(f"HvSocket connection failed: {type(exc).__name__} code={exc.errno}")
        sys.exit(1)
    print("HvSocket RDP negotiation confirmed" if ok else "Unexpected HvSocket RDP negotiation")
    sys.exit(0 if ok else 1)
