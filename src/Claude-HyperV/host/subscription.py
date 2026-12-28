"""Read a subscription once. Only individual, authenticated transport settings survive import."""
import base64
import http.client
import ipaddress
import re
import socket
import ssl
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

import yaml

LIMIT = 1024 * 1024
CIPHERS = {"aes-128-gcm", "aes-256-gcm", "chacha20-ietf-poly1305",
           "2022-blake3-aes-128-gcm", "2022-blake3-aes-256-gcm", "2022-blake3-chacha20-poly1305"}


def ipv4(value):
    ip = ipaddress.IPv4Address(value)
    if not ip.is_global or ip.is_multicast or ip.is_reserved:
        raise ValueError("public IPv4 required")
    return str(ip)


def port(value):
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError("invalid port")
    return value


def word(value, limit=512):
    if not isinstance(value, str) or not 0 < len(value) <= limit or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("invalid text")
    return value


def hostname(value):
    value = word(value, 253)
    try:
        ipaddress.ip_address(value)
    except ValueError:
        if not re.fullmatch(r"(?=.{1,253}$)(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z][a-zA-Z0-9-]{1,62}", value):
            raise ValueError("invalid hostname")
        return value.lower()
    return ipv4(value)


def resolve(value):
    value = hostname(value)
    if value[0].isdigit() and re.fullmatch(r"[\d.]+", value):
        return ipv4(value)
    addresses = [ipv4(row[4][0]) for row in socket.getaddrinfo(value, None, socket.AF_INET, socket.SOCK_STREAM)]
    return addresses[0]


class SubscriptionError(ValueError):
    """Only a numeric reason crosses the local process boundary."""
    def __init__(self, code):
        super().__init__("subscription read failed")
        self.code = code


def download(url):
    try:
        return _download(url)
    except SubscriptionError:
        raise
    except socket.gaierror:
        raise SubscriptionError(5) from None
    except TimeoutError:
        raise SubscriptionError(7) from None
    except ssl.SSLCertVerificationError:
        raise SubscriptionError(8) from None
    except ssl.SSLError:
        raise SubscriptionError(9) from None
    except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError,
            http.client.IncompleteRead, http.client.RemoteDisconnected):
        raise SubscriptionError(10) from None
    except (ValueError, TypeError, UnicodeError, http.client.InvalidURL):
        raise SubscriptionError(4) from None
    except (OSError, http.client.HTTPException):
        raise SubscriptionError(2) from None


def _download(url):
    word(url, 4096)
    origin = None
    for _ in range(4):
        u = urlsplit(url)
        if u.scheme != "https" or u.username is not None or u.password is not None or u.fragment:
            raise ValueError("HTTPS subscription required")
        host, endpoint = hostname(u.hostname), port(u.port or 443)
        if origin is not None and origin != (host, endpoint):
            raise SubscriptionError(11)
        origin = (host, endpoint)
        try:
            address = resolve(host)
        except ValueError:
            raise SubscriptionError(6) from None
        except IndexError:
            raise SubscriptionError(5) from None
        conn = http.client.HTTPSConnection(host, endpoint, timeout=8, context=ssl.create_default_context())
        conn._create_connection = lambda dest, timeout, source: socket.create_connection((address, endpoint), timeout)
        try:
            conn.request("GET", (u.path or "/") + ("?" + u.query if u.query else ""),
                         headers={"User-Agent": "clash.meta", "Accept-Encoding": "identity"})
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                url = urljoin(url, word(response.getheader("Location"), 4096))
                continue
            if response.status != 200:
                raise SubscriptionError({401: 12, 403: 12, 404: 13, 410: 13,
                                         429: 14}.get(response.status, 15))
            result = response.read(LIMIT + 1)
            if len(result) > LIMIT:
                raise SubscriptionError(16)
            # A captive portal or account page is not an empty catalog.
            if result[:256].lstrip().lower().startswith((b"<!doctype html", b"<html")):
                raise SubscriptionError(18)
            return result
        finally:
            conn.close()
    raise SubscriptionError(11)


def unbase(text):
    raw = "".join(text.split())
    return base64.b64decode(raw + "=" * (-len(raw) % 4), altchars=b"-_", validate=True).decode("utf-8-sig")


def from_uri(line):
    u = urlsplit(line)
    kind = {"hy2": "hysteria2", "hysteria2": "hysteria2", "trojan": "trojan", "ss": "ss", "vless": "vless"}[u.scheme]
    q = parse_qs(u.query, keep_blank_values=True, strict_parsing=True)
    if any(len(v) != 1 for v in q.values()):
        raise ValueError("duplicate option")
    q = {k: v[0] for k, v in q.items()}
    if q.keys() - {"sni","peer","allowInsecure","insecure","obfs","obfs-password","security","type","host","path","encryption","flow","alpn","fp","pbk","sid"}:
        raise ValueError("unsupported node option")
    if any(q[k].lower() not in ("0","false") for k in ("allowInsecure","insecure") if k in q):
        raise ValueError("insecure node")
    data = {"type": kind, "server": u.hostname, "port": u.port or 443}
    user = unquote(u.username or "")
    if kind == "ss":
        if q:
            raise ValueError("unsupported Shadowsocks options")
        cipher, secret = (user, unquote(u.password)) if u.password is not None else unbase(user).split(":", 1)
        data.update(cipher=cipher, password=secret)
    elif kind == "vless":
        if q.get("security") not in ("tls","reality") or q.get("encryption","none") != "none":
            raise ValueError("TLS required")
        data.update(uuid=user, tls=True)
        if "flow" in q:
            data["flow"] = q["flow"]
        if q["security"] == "reality":
            data["reality-opts"] = {"public-key": q["pbk"], "short-id": q.get("sid","")}
    else:
        data["password"] = user + (":" + unquote(u.password) if u.password is not None else "")
    for key in ("obfs","obfs-password"):
        if key in q:
            data[key] = q[key]
    if q.get("sni") or q.get("peer"):
        data["servername" if kind=="vless" else "sni"] = q.get("sni") or q["peer"]
    if "fp" in q:
        data["client-fingerprint"] = q["fp"]
    if "alpn" in q:
        data["alpn"] = q["alpn"].split(",")
    if "type" in q:
        data["network"] = q["type"]
        if q["type"] == "ws":
            data["ws-opts"] = {"path":q.get("path","/"), "headers":{"Host":q["host"]} if "host" in q else {}}
    return data


def clean(node):
    if not isinstance(node, dict):
        raise ValueError("expected a node")
    kind = node["type"]
    common = {"name","type","server","port","udp","ip-version"}
    fields = {"ss":{"cipher","password"}, "trojan":{"password","sni","network","ws-opts","alpn","client-fingerprint"},
              "hysteria2":{"password","sni","obfs","obfs-password","up","down","alpn","fingerprint"},
              "vless":{"uuid","tls","servername","network","ws-opts","alpn","client-fingerprint","reality-opts","flow"}}
    if kind not in fields or node.keys() - common - fields[kind] - {"skip-cert-verify"} or node.get("skip-cert-verify",False) is not False:
        raise ValueError("unsupported or insecure node")
    out = {"name":"upstream","type":kind,"server":hostname(node["server"]),"port":port(node["port"]),"ip-version":"ipv4"}
    if kind == "ss":
        if node["cipher"] not in CIPHERS:
            raise ValueError("unsupported cipher")
        out["cipher"] = node["cipher"]
    if kind != "vless":
        out["password"] = word(node["password"])
    else:
        from uuid import UUID
        out["uuid"] = str(UUID(node["uuid"]))
        if node.get("tls") is not True:
            raise ValueError("TLS required")
        out["tls"] = True
    if kind != "ss":
        out["skip-cert-verify"] = False
        sni = "servername" if kind=="vless" else "sni"
        out[sni] = hostname(node.get(sni) or out["server"])
    if kind == "hysteria2" and ("obfs" in node or "obfs-password" in node):
        if node.get("obfs") != "salamander":
            raise ValueError("unsupported obfuscation")
        out.update(obfs="salamander", **{"obfs-password":word(node["obfs-password"])})
    if "fingerprint" in node:
        fp = word(node["fingerprint"]).replace(":","")
        if not re.fullmatch("[a-fA-F0-9]{64}",fp):
            raise ValueError("invalid certificate fingerprint")
        out["fingerprint"]=fp
    for field, pattern in (("client-fingerprint",r"chrome|firefox|safari|edge|ios|android|random|randomized"),("flow",r"xtls-rprx-vision")):
        if field in node:
            if not re.fullmatch(pattern, word(node[field])):
                raise ValueError("unsupported transport setting")
            out[field] = node[field]
    if "reality-opts" in node:
        r = node["reality-opts"]
        if set(r)-{"public-key","short-id"} or not re.fullmatch(r"[A-Za-z0-9_-]{43}",r["public-key"]) or not re.fullmatch(r"(?:[a-fA-F0-9]{2}){0,8}",r.get("short-id","")):
            raise ValueError("invalid reality identity")
        out["reality-opts"]=dict(r)
    if "alpn" in node:
        a = node["alpn"]
        if not isinstance(a,list) or not a or len(a)>4 or any(x not in ("h3","h2","http/1.1") for x in a):
            raise ValueError("invalid ALPN")
        out["alpn"]=a
    if node.get("network","tcp") not in ("tcp","ws") or ("ws-opts" in node and node.get("network")!="ws"):
        raise ValueError("unsupported transport")
    if node.get("network")=="ws":
        w = node.get("ws-opts",{})
        h = w.get("headers",{})
        path = word(w.get("path","/"),1024)
        if set(w)-{"path","headers"} or set(h)-{"Host"} or not path.startswith("/"):
            raise ValueError("unsupported WebSocket options")
        out.update(network="ws", **{"ws-opts":{"path":path,"headers":{"Host":hostname(h["Host"])} if h else {}}})
    return out


def nodes(raw):
    if len(raw)>LIMIT:
        raise ValueError("subscription too large")
    src = raw.decode("utf-8-sig").strip()
    if not src:
        return []
    if re.fullmatch(r"[A-Za-z0-9+/=_\s-]+",src):
        src = unbase(src).strip()
    is_uri = "://" in src.splitlines()[0] and not src.lstrip().startswith(("{","[","#","proxies:"))
    if is_uri:
        items = src.splitlines()
    else:
        # Reject aliases, custom structure expansion and deeply nested inputs before constructing objects.
        depth=0
        for count,event in enumerate(yaml.parse(src)):
            if isinstance(event,(yaml.MappingStartEvent,yaml.SequenceStartEvent)): depth+=1
            if isinstance(event,(yaml.MappingEndEvent,yaml.SequenceEndEvent)): depth-=1
            if count>80000 or depth>32 or isinstance(event,yaml.AliasEvent):
                raise ValueError("subscription structure unsupported")
        doc=yaml.safe_load(src)
        items=doc.get("proxies",[]) if isinstance(doc,dict) else []
    if not isinstance(items,list) or len(items)>4096:
        raise ValueError("invalid subscription")
    result=[]
    for item in items:
        try:
            node=clean(from_uri(item.strip()) if is_uri else item)
        except (ValueError, KeyError, TypeError, AttributeError, UnicodeError):
            continue
        result.append(node)
        if len(result)==256: break
    return result
