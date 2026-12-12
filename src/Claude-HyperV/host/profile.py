"""Accept only authenticated local profiles created by the network wizard."""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def read_selection(name):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,42}",name):
        raise ValueError("invalid profile name")
    p = json.loads((ROOT/"profiles"/(name+".json")).read_text(encoding="utf-8-sig"))
    return validate_selection(p)

def validate_selection(p):
    if p.get("transport")=="guided-route-v1":
        from simple_route import parts
        parts(p)
        return p
    raise ValueError("Unsupported route profile")

def load_profile(name):
    return load_selection(read_selection(name))

def load_selection(p):
    if p.get("transport")=="guided-route-v1":
        from simple_route import guest_nodes
        return p,guest_nodes(p)
    raise ValueError("Unsupported route profile")

if __name__=="__main__":
    try:
        if sys.argv[1] in ("selected","validate"):
            p=read_selection(sys.argv[2]) if sys.argv[1]=="selected" else load_profile(sys.argv[2])[0]
            keys=["expectedIPv4","firstHopIPv4","firstHopPort"]
            if p.get("transport")=="guided-route-v1":
                keys += [k for k in ("mode","vpnGuid","socksIPv4","socksPort") if k in p]
            print(json.dumps({k:p[k] for k in keys}))
        else:
            raise ValueError("no credential export to console")
    except Exception:
        sys.exit("Invalid profile or local secret source; no values emitted.")
