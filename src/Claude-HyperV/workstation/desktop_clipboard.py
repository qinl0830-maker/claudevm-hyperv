"""Preserve existing restrictions and exclude files from the RDP clipboard."""
import configparser
import os
import re
import sys
import tempfile
from pathlib import Path

KEYS = ("RestrictInboundClipboard", "RestrictOutboundClipboard")
CONFIG = Path("/etc/xrdp/sesman.ini")


def restrictions(value):
    tokens = {part.strip().lower() for part in value.split(",")}
    if tokens <= {"all", "yes", "true", "1"}:
        return {"all"}
    if tokens <= {"none", "no", "false", "0"}:
        return set()
    if not tokens <= {"text", "file", "image"}:
        raise ValueError("Unknown clipboard restriction")
    return tokens


def check(text):
    config = configparser.RawConfigParser(strict=False, inline_comment_prefixes=(";", "#"))
    config.read_string(text)
    return all(restrictions(config.get("Security", key)) & {"file", "all"} for key in KEYS)


def install(path):
    text = path.read_text()
    section = re.search(r"(?ims)^\[Security\][^\n]*\n.*?(?=^\[|\Z)", text)
    if section is None:
        raise ValueError("Missing security section")
    body = section[0]
    for key in KEYS:
        pattern = r"(?im)^([ \t]*" + key + r"[ \t]*=[ \t]*)([^;#\n]*)(.*)$"
        matches = list(re.finditer(pattern, body))
        if len(matches) != 1:
            raise ValueError("Unknown clipboard schema")
        match = matches[0]
        values = restrictions(match[2])
        if not values & {"all", "file"}:
            body = body[:match.start(2)] + ",".join(sorted(values | {"file"})) + body[match.end(2):]
    updated = text[:section.start()] + body + text[section.end():]
    if not check(updated):
        raise ValueError("Clipboard restriction not confirmed")
    if updated != text:
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
                temp = Path(output.name)
                output.write(updated)
                os.fchmod(output.fileno(), path.stat().st_mode & 0o777)
            os.replace(temp, path)
        finally:
            if temp:
                temp.unlink(missing_ok=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--install"]:
        install(CONFIG)
    else:
        from session_io import handle, serve
        def status(request):
            reply = handle(request)
            if request.get("op") == "session-status":
                try:
                    reply["clipboardFilesBlocked"] = bool(check(CONFIG.read_text()))
                except (OSError, ValueError, configparser.Error):
                    reply["clipboardFilesBlocked"] = False
            return reply
        serve(status)
