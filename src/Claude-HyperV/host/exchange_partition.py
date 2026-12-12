"""Identify only the data partition of the project exchange VHDX, read-only."""
import struct
import sys
import uuid
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/bootstrap-reader"))
from dissect.hypervisor.disk.vhdx import VHDX
from dissect.util.stream import RangeStream


def partition():
    with (ROOT / "shared/CVMFILES.vhdx").open("rb") as stream:
        disk = VHDX(RangeStream(stream, 0, stream.seek(0, 2)))
        if disk.has_parent or disk.size != 4 * 1024**3:
            raise ValueError("unexpected exchange disk")
        disk.seek(512)
        header = disk.read(512)
        lba, count, size, checksum = struct.unpack_from("<QIII", header, 72)
        if header[:8] != b"EFI PART" or lba != 2 or size != 128 or not 0 < count <= 128:
            raise ValueError("unexpected exchange partition table")
        disk.seek(lba * 512)
        entries = disk.read(count * size)
        if zlib.crc32(entries) != checksum:
            raise ValueError("exchange GPT checksum differs")
        parts = []
        for offset in range(0, len(entries), size):
            row = entries[offset:offset+size]
            if str(uuid.UUID(bytes_le=row[:16])) == "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7":
                start, end = struct.unpack_from("<QQ", row, 32)
                if not 0 < start < end < disk.size // 512:
                    raise ValueError("exchange partition outside disk")
                disk.seek(start * 512 + 3)
                if disk.read(8) == b"EXFAT   ":
                    parts.append(str(uuid.UUID(bytes_le=row[16:32])))
        if len(parts) != 1:
            raise ValueError("exchange exFAT partition unavailable or ambiguous")
        return parts[0]
