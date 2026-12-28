"""Local wizard profiles. Secret-bearing objects travel only through DPAPI or the local control pipe."""
import base64
import json
import re
import sys
from pathlib import Path
from uuid import UUID

import yaml

from route_core import LAN, ROOT, config, entry, new_identity, protect, start
from subscription import SubscriptionError, clean, download, hostname, ipv4, nodes, port, resolve, word

PORTS = {"vpn":18444, "subscription":18445}
KIND = "guided-route-v1"


def wrap(obj):
    return base64.b64encode(protect(json.dumps(obj, ensure_ascii=False).encode(), True)).decode("ascii")


def unwrap(token):
    if not isinstance(token,str) or len(token)>48000:
        raise ValueError("invalid protected settings")
    return json.loads(protect(base64.b64decode(token,validate=True), False))


def static_exit(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Static public egress IPv4 is required")
    return ipv4(value.strip())


def create(data):
    mode = data["mode"]
    if mode not in PORTS:
        raise ValueError("invalid network mode")
    server = hostname(data["address"])
    expected = static_exit(data.get("expected"))
    address = resolve(server)
    exit_node = {"name":"exit", "type":"socks5","server":address, "port":port(data["port"]),
                 "username":word(data["username"],255), "password":word(data["password"],255),
                 "tls":data.get("tls",False),"dialer-proxy":"entry","skip-cert-verify":False}
    if len(exit_node["username"].encode())>255 or len(exit_node["password"].encode())>255 or type(exit_node["tls"]) is not bool:
        raise ValueError("invalid SOCKS5 credentials or TLS setting")
    if exit_node["tls"]:
        exit_node["sni"]=hostname(data.get("sni") or server)
    public={"transport":KIND,"mode":mode,"firstHopIPv4":LAN,"firstHopPort":PORTS[mode],
            "socksIPv4":address,"socksPort":exit_node["port"],"expectedIPv4":expected}
    if mode=="subscription":
        upstream=clean(unwrap(data["choice"])["subscriptionNode"])
        upstream["server"]=resolve(upstream["server"])
        if upstream["server"]==address:
            raise ValueError("entry must differ from exit")
    else:
        public["vpnGuid"]=str(UUID(data["vpnGuid"]))
        upstream=None
    payload={"public":public.copy(),"exit":exit_node,"identity":new_identity(),"upstream":upstream}
    return dict(public,protected=wrap(payload))


def parts(p):
    static_exit(p.get("expectedIPv4"))
    private=unwrap(p["protected"])
    if private["public"]!={k:v for k,v in p.items() if k!="protected"}:
        raise ValueError("profile integrity mismatch")
    if p["transport"]!=KIND or (p["firstHopIPv4"],p["firstHopPort"])!=(LAN,PORTS[p["mode"]]):
        raise ValueError("invalid relay endpoint")
    return private


def guest_nodes(p):
    private=parts(p)
    return [entry(private["identity"],port=p["firstHopPort"]),private["exit"]]


def relay_config(p,interface):
    private=parts(p)
    cfg=config(private["identity"],port=p["firstHopPort"],interface=interface)
    if p["mode"]=="vpn":
        if not interface:
            raise ValueError("no tunnel interface")
        upstream=cfg["proxies"][0]
        upstream["name"]="upstream"
    else:
        upstream=clean(private["upstream"])
        ipv4(upstream["server"])
    cfg["proxies"]=[upstream]
    cfg["rules"]=[f'AND,((IP-CIDR,{ipv4(p["socksIPv4"])}/32,no-resolve),(DST-PORT,{port(p["socksPort"])}),(NETWORK,TCP)),upstream',"MATCH,REJECT"]
    return cfg


def negative_test_profile(profile):
    private=parts(profile)
    other="1.1.1.1" if profile["expectedIPv4"]=="93.184.216.34" else "93.184.216.34"
    private["public"]["expectedIPv4"]=other
    return dict(private["public"], protected=wrap(private))


def cli():
    if len(sys.argv)==4 and sys.argv[1]=="negative-test":
        from profile import read_selection
        sys.path.insert(0,str(ROOT/"app"))
        from profile_form import save
        if not re.fullmatch(r"negative-[a-f0-9]{32}",sys.argv[3]):
            raise ValueError("invalid acceptance fixture name")
        save(sys.argv[3],negative_test_profile(read_selection(sys.argv[2])),ROOT)
        return 0
    if sys.argv[1:]==["catalog"]:
        url=json.loads(sys.stdin.buffer.readline(16384).decode("utf-8-sig"))
        try:
            raw=download(url)
        except SubscriptionError as exc:
            return exc.code
        except Exception:
            return 1
        try:
            catalog=nodes(raw)
        except (ValueError, TypeError, UnicodeError, yaml.YAMLError):
            return 3
        if not catalog:
            return 3
        result=[{"label":f'{i+1}. {n["type"]}   {n["server"]}:{n["port"]}',
                 "choice":wrap({"subscriptionNode":n})} for i,n in enumerate(catalog)]
        print(json.dumps(result))
        return 0
    if len(sys.argv)==4 and sys.argv[1]=="start":
        from profile import read_selection
        p=read_selection(sys.argv[2])
        mode=p["mode"]
        exe=ROOT/"tools"/("route-"+mode)/("CVM-Route-"+mode+".exe")
        cfg=relay_config(p,sys.argv[3])
        start(cfg,exe)
        return 0
    return 1


if __name__=="__main__":
    try:
        sys.exit(cli())
    except Exception:
        sys.exit(1)
