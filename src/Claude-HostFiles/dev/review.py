"""Single-action approval. Only the installed, verified Windows dialog can answer."""
import base64
import hashlib
import os
from pathlib import Path
import secrets
import subprocess

EXPECTED = "@REVIEW_SHA256@"
DIALOG = Path(__file__).resolve().with_name("Review.exe")


def confirm(title, detail, diff, offer=None):
    """offer=(text, function) shows a box the owner can tick. The function is called when it was ticked and approved."""
    if not all(isinstance(value, str) and value for value in (title, detail, diff)):
        return False
    challenge = secrets.token_hex(24).encode("ascii")
    fields = [base64.b64encode(value.encode("utf-8")) for value in (title, detail, diff, *(offer[:1] if offer else ()))]
    if sum(map(len, fields)) > 8 * 1024 * 1024:
        raise ValueError("本次差异过大，请拆分后重新编译。")
    if DIALOG.resolve() != DIALOG or DIALOG.stat().st_nlink != 1:
        raise ValueError("审批程序路径异常，操作已停止。")
    with DIALOG.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest().upper() != EXPECTED:
            raise ValueError("审批程序与本机安装记录不符，操作已停止。")
    try:
        reply = subprocess.run(
            [str(DIALOG)], cwd=DIALOG.parent,
            input=b"\n".join([challenge, *fields]) + b"\n",
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW, timeout=130,
        )
    except subprocess.TimeoutExpired:
        return False
    if offer and reply.returncode == 0 and secrets.compare_digest(reply.stdout, challenge+b"+"):
        offer[1]()
        return True
    return reply.returncode == 0 and secrets.compare_digest(reply.stdout, challenge)
