"""Is it the controller that is away, or the way to it? A server that is switched off for the night looks the same as a network that a change
has broken: nothing answers. The difference is in the neighbours: when other devices in the controller's network still answer, the network is fine."""
import ipaddress
import re
import select
import socket
import struct
import time

import stats

MOST = 1024


def network(lans, ip):
    """The one of [(device, IPv4Interface, vlan)] that this address lives in."""
    try:
        ip = ipaddress.ip_address(ip)
    except ValueError:
        return None
    return next((n for n in lans if ip in n[1].network), None)


def neighbours(dev, lan, first=(), wait=2.0):
    """{ip: mac} of who answers in this network now. Asked with ARP, which every device answers, whatever its firewall says."""
    try:
        mac = bytes.fromhex(stats.read("/sys/class/net/%s/address" % dev).replace(":", ""))
        s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0806))
    except (OSError, ValueError, AttributeError):
        return {}
    found = {}

    def listen(seconds):
        end = time.monotonic() + seconds
        while True:
            left = end - time.monotonic()
            if not select.select([s], [], [], max(0, left))[0]:
                return
            p = s.recv(200)
            if len(p) >= 42 and p[12:14] == b"\x08\x06" and p[20:22] == b"\0\2" and p[22:28] != mac:
                ip = ipaddress.ip_address(p[28:32])
                if ip in lan.network:
                    found[str(ip)] = p[22:28].hex(":")
            if left <= 0:
                return
    with s:
        try:
            s.bind((dev, 0))
        except OSError:
            return {}
        ask = [ipaddress.ip_address(i) for i in first]
        ask += [i for i in lan.network.hosts() if i not in ask] if lan.network.num_addresses <= MOST else []
        try:
            for n, ip in enumerate(ask):
                if ip != lan.ip:
                    s.send(b"\xff" * 6 + mac + struct.pack("!HHHBBH", 0x806, 1, 0x800, 6, 4, 1) + mac + lan.ip.packed + b"\0" * 6 + ip.packed)
                if n % 32 == 31:
                    listen(0.02)
            listen(wait)
        except OSError:
            pass
    return found


def lost(ip, port, now, new):
    """Why these settings would certainly cut off the controller, or "". `now` and `new`: the extras of apply.build; `port`: the socket that the
    controller is behind (None: not known)."""
    have = network(now.get("lan") or [], ip)
    if not have:
        return ""
    vlan = have[2]
    if not network(new["lan"], ip) and vlan not in [n[2] for n in new["lan"]]:
        return ("in UniFi this router has no network %s (VLAN %d), and the UniFi server is in it. Look in UniFi under Settings, Networks: that network must "
                "exist there, with this gateway as its router" % (have[1].network, vlan))
    ports = [p for p in (new.get("ports") or {}).values() if not p["wan"]]
    at = next((p for p in ports if p["dev"] == port), None)
    if at and any(p["on"] for p in ports) and not (at["on"] and (at["own"] == vlan or vlan in at["tagged"])):
        return ("in UniFi the socket %s of this router %s, and the UniFi server is behind that socket. Look in UniFi at the ports of the gateway: "
                "that port must be on, and allow all networks" % (port, "does not carry VLAN %d" % vlan if at["on"] else "is off"))
    return ""


def facts(ip, port, before, now, new):
    """What a cut looks like from here, for who has to find out why. No passwords or keys are in it."""
    out = []
    for name, x in (("before", now), ("after", new)):
        n = network(x.get("lan") or [], ip)
        out.append("%s: controller %s in %s; networks %s; ports %s" % (
            name, ip, "%s VLAN %d on %s" % (n[1], n[2], n[0]) if n else "no network of this router",
            ", ".join("%s=%d" % (i[1], i[2]) for i in x.get("lan") or []),
            "; ".join("%s %s%s" % (p["dev"], "own %s tagged %s" % (p["own"], ",".join(map(str, p["tagged"])) or "none") if p["on"] else "off",
                                   " (internet)" if p["wan"] else "") for p in (x.get("ports") or {}).values())))
    out.append("the controller was behind socket %s; before the change %d devices answered in its network" % (port or "unknown", len(before)))
    n = network(new.get("lan") or [], ip)
    if n:
        got = neighbours(n[0], n[1], before)
        out.append("now %d answer%s" % (len(got), ", also the controller" if ip in got else ", not the controller"))
    for cmd in (("ip", "-br", "addr"), ("ip", "route", "get", ip), ("ip", "neigh", "show", ip), ("bridge", "vlan"), ("bridge", "link")):
        out.append("$ " + " ".join(cmd))
        out += ["  " + l for l in stats.out(*cmd).splitlines()[:60]]
    out.append("$ dmesg")
    out += ["  " + re.sub(r"(?i)([0-9a-f]{2}:){3}(?=([0-9a-f]{2}:){2})", "xx:xx:xx:", l) for l in stats.out("dmesg").splitlines()[-25:]]
    return "\n".join(out)
