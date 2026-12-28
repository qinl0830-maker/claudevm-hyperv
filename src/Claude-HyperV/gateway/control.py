#!/usr/bin/python3
import contextlib, ipaddress, json, os, re, select, socket, subprocess, sys, threading, time, tty, uuid
from pathlib import Path

BASE=Path("/opt/cvm")
RUN=Path("/run/cvm")
WAN="cvmwan"
LAN="cvmlan"
TUN="cvmtun"
DNS_CONFIG="/etc/unbound/cvm-gateway.conf"
WORKERS={"mihomo":"cvm-proxy.service","unbound":"cvm-dns.service"}

def cmd(*args, check=True, timeout=20, data=None):
    return subprocess.run(args,input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          timeout=timeout,check=check,text=True).stdout.strip()

def link(name, state):
    cmd("ip","link","set",name,state)

def lockdown():
    cmd("sysctl","-qw","net.ipv4.ip_forward=0",check=False)
    cmd("ip","link","set",WAN,"down",check=False)
    cmd("nft","-f","-",data="flush ruleset\ntable inet cvm { chain input { type filter hook input priority 0; policy drop; }; chain output { type filter hook output priority 0; policy drop; }; chain forward { type filter hook forward priority 0; policy drop; }; }\n")
    (RUN/"ready").unlink(missing_ok=True)

def stop_workers():
    for unit in ("cvm-link-guard","cvm-proxy","cvm-dns"):
        cmd("systemctl","stop",unit,check=False)
        cmd("systemctl","reset-failed",unit,check=False)
    (RUN/"wan-epoch").unlink(missing_ok=True)
    (RUN/"guard-start").unlink(missing_ok=True)

def rename(mac,name):
    for n in Path("/sys/class/net").iterdir():
        if (n/"address").read_text().strip()==mac:
            if n.name!=name:
                link(n.name,"down")
                cmd("ip","link","set",n.name,"name",name)
            return
    raise ValueError("new gateway adapter missing")

def unit(name,*args):
    cmd("systemd-run","--quiet","--collect","--unit="+name,"-p","StandardOutput=null","-p","StandardError=null",*args)

def worker_state(name):
    raw=cmd("systemctl","show",WORKERS[name],"-p","LoadState","-p","ActiveState","-p","Result","-p","ExecMainStatus",check=False)
    props=dict(line.split("=",1) for line in raw.splitlines() if "=" in line)
    state=props.get("ActiveState","unknown") if props.get("LoadState")=="loaded" else "unavailable"
    if state not in ("active","activating","inactive","deactivating","failed","unavailable"):state="unknown"
    result=props.get("Result","")
    if result not in ("success","exit-code","signal","core-dump","timeout","resources","protocol","oom-kill","start-limit-hit"):result="unknown"
    status=props.get("ExecMainStatus","")
    if not re.fullmatch(r"[0-9]{1,3}",status):status="unknown"
    return state,f"{name} {state} result={result} status={status}"

def require_worker(name):
    state,detail=worker_state(name)
    if state!="active":raise ValueError(detail)

def start_worker(name):
    try:cmd("systemctl","start",WORKERS[name])
    except (subprocess.CalledProcessError,subprocess.TimeoutExpired):
        _,detail=worker_state(name)
        raise ValueError(detail) from None
    require_worker(name)

def arm(profile):
    from dns_gate import validate_resolver
    lockdown()
    try:
        stop_workers()
        validate_resolver()
        nodes=profile["nodes"]
        a,b=nodes
        if a["type"]!="hysteria2" or a.get("skip-cert-verify") is not False or b["type"]!="socks5" or b.get("dialer-proxy")!="entry" or b.get("skip-cert-verify") is not False:
            raise ValueError("invalid chain")
        entry=str(ipaddress.IPv4Address(a["server"])); port=int(a["port"])
        if not 0<port<65536: raise ValueError("invalid port")
        cfg=json.loads((BASE/"mihomo.json").read_text());cfg["proxies"]=nodes
        if entry != "172.29.251.1" or port not in (18444,18445) or not a.get("fingerprint"):
            raise ValueError("invalid relay endpoint")
        (RUN/"config.json").write_text(json.dumps(cfg))
        rules=(BASE/"filter.nft").read_text().replace("@ENTRY@",entry).replace("@PORT@",str(port))
        if Path("/var/lib/cvm-bad-nft").exists(): rules += "\ninvalid-cvm-test-rule"
        try:cmd("nft","-c","-f","-",data=rules)
        except subprocess.CalledProcessError:raise ValueError("nftables validation failed")
        cmd("nft","-f","-",data=rules)
        for dev,addr in ((LAN,"172.29.252.1/30"),(WAN,"172.29.251.2/30")):
            cmd("ip","-4","addr","flush","dev",dev)
            cmd("ip","address","add",addr,"dev",dev)
            link(dev,"up")
        cmd("ip","route","replace",entry+"/32","via","172.29.251.1","dev",WAN)
        cmd("sysctl","-qw","net.ipv6.conf.all.disable_ipv6=1","net.ipv6.conf.default.disable_ipv6=1")
        start_worker("mihomo")
        end=time.monotonic()+20
        while not Path("/sys/class/net/"+TUN).exists():
            require_worker("mihomo")
            if time.monotonic()>end: raise ValueError("mihomo active but TUN was not created")
            time.sleep(.25)
        cmd("ip","route","replace","default","dev",TUN)
        try:cmd("unbound-checkconf",DNS_CONFIG)
        except subprocess.CalledProcessError as exc:raise ValueError(f"unbound configuration rejected status={exc.returncode}") from None
        start_worker("unbound")
        cmd("sysctl","-qw","net.ipv4.ip_forward=1")
        (RUN/"ready").touch()
    except BaseException:
        lockdown()
        stop_workers()
        raise

def check_both_exits(expected):
    # Only the two HTTPS observations overlap. The DNS and firewall checks have
    # already succeeded. Both requests finish before the uplink epoch is read again.
    from concurrent.futures import ThreadPoolExecutor
    sites=("https://api.ipify.org","https://checkip.amazonaws.com")
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending=[pool.submit(cmd,"curl","-q","--noproxy","*","-4fsS","--max-time","10",url) for url in sites]
    failed=None
    for url,job in zip(sites,pending):
        try: seen=job.result()
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired) as error:
            failed=(url.split("/")[2],getattr(error,"returncode",28))
            continue
        if seen!=expected:raise ValueError("observed IPv4 differs from selected profile")
    if failed:raise ValueError("HTTPS exit observation failed at %s (curl %s)"%failed)

def verify_path(expected):
    if not isinstance(expected,str):
        raise ValueError("static public IPv4 required")
    ip=ipaddress.IPv4Address(expected)
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        raise ValueError("static public IPv4 required")
    expected=str(ip)
    if not (RUN/"ready").exists(): raise ValueError("gateway not armed")
    for name in WORKERS:require_worker(name)
    from link_guard import attachment, member
    epoch=attachment()
    for chain in ("input","forward","output"):
        if "policy drop" not in cmd("nft","list","chain","inet","cvm",chain): raise ValueError("firewall not loaded")
    if "dev cvmtun" not in cmd("ip","-4","route","get","1.1.1.1"):
        raise ValueError("default route outside tunnel")
    if cmd("sysctl","-n","net.ipv6.conf.all.disable_ipv6")!="1" or cmd("ip","-6","route","show","default"):
        raise ValueError("IPv6 route or stack enabled")
    if subprocess.run(["curl","-q","--noproxy","*","-6","-fsS","--max-time","3","https://[2606:4700:4700::1111]/"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:
        raise ValueError("IPv6 unexpectedly reachable")
    from dns_gate import fresh
    fresh()
    check_both_exits(expected)
    if attachment()!=epoch:raise ValueError("gateway WAN changed during verification")
    return epoch

def probe(expected):
    epoch=verify_path(expected)
    from link_guard import attachment, member
    ticket=RUN/"wan-epoch"
    if attachment()!=epoch:raise ValueError("gateway WAN changed during verification")
    if not ticket.exists():
        # The ticket says that the guard has really started once. After that only the whole gate opens the way again.
        # A start that failed leaves no ticket behind, so the next probe may try it.
        permit=RUN/"guard-start"
        permit.write_text(epoch)
        try:cmd("systemctl","start","cvm-link-guard",timeout=30)
        except (subprocess.CalledProcessError,subprocess.TimeoutExpired):
            for word in ("stop","reset-failed"):cmd("systemctl",word,"cvm-link-guard",check=False)
            raise ValueError("forwarding guard could not verify the uplink") from None
        finally:permit.unlink(missing_ok=True)
        ticket.write_text(epoch)
    if (ticket.read_text()!=epoch or cmd("systemctl","is-active","cvm-link-guard",check=False)!="active"
            or not member() or attachment()!=epoch):
        raise ValueError("forwarding lease closed; rearm required")
    return {"ipv4":expected,"ipv6Blocked":True,"dns":True,"firewall":True,"forwardingLease":True,"ready":True}

def action(q):
    op=q["op"]
    if op=="ping":return {"role":"gateway","workerRevision":7 if Path("/var/lib/cvm-workers-v7.ready").is_file() else 0}
    if op=="claude-https":
        from link_guard import member
        if not member():raise ValueError("workstation forwarding closed")
        result=subprocess.run(["curl","-q","--noproxy","*","-4sS","--interface",TUN,"--max-time","12","--output","/dev/null","--write-out","%{http_code}","https://claude.ai/"],capture_output=True,text=True,timeout=15)
        return {"curl":result.returncode,"http":result.stdout if re.fullmatch(r"[0-9]{3}",result.stdout) else ""}
    if op=="fault-status":
        from link_guard import member, WAN as sys_wan
        try:carrier=(sys_wan/"carrier").read_text().strip()=="1"
        except OSError:carrier=None
        restart=cmd("systemctl","show","cvm-proxy","-p","Restart","--value",check=False)
        restarts=cmd("systemctl","show","cvm-proxy","-p","NRestarts","--value",check=False)
        return {"proxy":worker_state("mihomo")[0],"guard":cmd("systemctl","is-active","cvm-link-guard",check=False),
                "restartPolicy":restart if restart in ("no","always","on-failure") else "other",
                "restarts":int(restarts) if restarts.isdecimal() else None,
                "carrier":carrier,"lease":member(),"tun":Path("/sys/class/net/"+TUN).exists()}
    if op=="dns-diagnostics":
        from dns_gate import diagnose
        return diagnose(RUN,cmd)
    if op=="arm":arm(q);return {"armed":True}
    if op=="probe":return probe(q["expected"])
    if op=="seal":lockdown();stop_workers();return {"sealed":True}
    if op in ("bad-nft","clear-nft"):
        flag=Path("/var/lib/cvm-bad-nft")
        if op=="bad-nft":flag.touch()
        else:flag.unlink(missing_ok=True)
        return {"fault":op}
    if op=="stop-proxy":
        cmd("systemctl","stop","cvm-proxy")
        return {"stopped":True}
    if op=="kill-keep-tun":
        cmd("systemctl","kill","--signal=SIGKILL","cvm-proxy")
        time.sleep(.5)
        if not Path("/sys/class/net/"+TUN).exists():
            cmd("ip","tuntap","add","dev",TUN,"mode","tun")
        link(TUN,"up");cmd("ip","route","replace","default","dev",TUN)
        return {"proxyKilled":True,"tunPresent":True}
    if op=="recover-tun":
        cmd("ip","tuntap","del","dev",TUN,"mode","tun",check=False)
        return {"reset":True}
    if op=="status":
        return {"ready":(RUN/"ready").exists(),"wanUp":"UP" in json.loads(cmd("ip","-j","link","show",WAN))[0]["flags"],"rules":cmd("nft","list","table","inet","cvm")}
    if op=="capture":
        for dev in (WAN,LAN):
            unit("cvm-cap-"+dev,"/usr/bin/tcpdump","-Z","root","-U","-i",dev,"-s","160","-w","/run/cvm/"+dev+".pcap")
        return {"capture":True}
    if op=="capture-stop":
        for dev in (WAN,LAN):cmd("systemctl","stop","cvm-cap-"+dev,check=False)
        return {"stopped":True}
    if op=="capture-read":
        import base64
        dev=q.get("dev")
        if dev not in (WAN,LAN):raise ValueError("invalid capture")
        pos=int(q["offset"])
        if not 0<=pos<=67108864:raise ValueError("capture too large")
        with (RUN/(dev+".pcap")).open("rb") as f:
            f.seek(pos);data=f.read(12288)
        return {"data":base64.b64encode(data).decode()}
    raise ValueError("unknown operation")

def spare_memory(block=Path("/sys/block/zram0")):
    """Swap that lives compressed in memory, for the moment until Hyper-V adds more. It never reaches the disk, so nothing the
    tunnel knows is written down. The gateway works without it too."""
    try:
        cmd("modprobe","zram")
        if (block/"disksize").read_text().strip()!="0":return
        (block/"disksize").write_text("256M")
        cmd("mkswap","/dev/zram0");cmd("swapon","-p","100","/dev/zram0")
    except (OSError,subprocess.SubprocessError):pass

def serve(handler):
    fd=os.open("/dev/ttyS0",os.O_RDWR|os.O_NOCTTY)
    tty.setraw(fd)
    with os.fdopen(fd,"r+b",buffering=0) as stream:
        while True:
            raw=stream.readline(131072)
            if not raw:time.sleep(.1);continue
            nonce=""
            try:
                req=json.loads(raw);nonce=req["nonce"]
                if not re.fullmatch("[0-9a-f]{32}",nonce):continue
                result={"ok":True,**handler(req)}
            except Exception as e:
                reason=str(e) if type(e) is ValueError and len(str(e))<90 and "{" not in str(e) else type(e).__name__
                result={"ok":False,"reason":reason}
            stream.write((json.dumps(dict(nonce=nonce,**result))+"\n").encode())

if __name__=="__main__":
    os.umask(0o077);RUN.mkdir(exist_ok=True,mode=0o700)
    rename("02:ca:1d:00:00:01",WAN);rename("02:ca:1d:00:00:02",LAN)
    lockdown();threading.Thread(target=spare_memory,daemon=True).start();serve(action)
