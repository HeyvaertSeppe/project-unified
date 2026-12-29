"""Reads the machine and builds what a gateway reports to UniFi, and what the page shows."""
import ipaddress
import json
import logging
import os
import re
import signal
import subprocess
import time

LOG = logging.getLogger("gateway")
MISSED = 3    # so many failed pings in a row, one every 15 s, are an outage
LEVEL = 5     # which generation of UniFi's configuration format to ask for; see tests/recorded
FEATURES = {f: LEVEL for f in (
    "bridge-firewall firewall/filter firewall/mangle firewall/nat firewall/sets firewall/settings qos qos/ip routes/static "
    "routes/tables services/ddns services/dhcpServers services/dnsForwarder services/igmpProxy services/l2tpServer "
    "services/lldp services/mdns services/ntpClient services/radius-profiles services/radiusServer services/sshServer "
    "services/systemLog services/upnp services/wanFailover sla/monitors sla/policies system system/users vlans "
    "vpn/ipsec vpn/ipsec/site-to-site services/discoveryResponder").split()}
# From 6 up OpenVPN servers are included; WireGuard servers from 7.
FEATURES.update({"interfaces": 40, "vpn/wireguard/servers": 7, "vpn/openvpn/peers": 30})


def out(*cmd, timeout=10):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout, text=True).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def jout(*cmd):
    try:
        return json.loads(out(*cmd) or "null")
    except ValueError:
        return None


def mask(prefix):
    return str(ipaddress.ip_network("0.0.0.0/%d" % prefix).netmask)


class Stats:
    def __init__(self):
        self.prev, self.cpu, self.pings, self.clients, self.clients_t = {}, None, [], {}, 0
        self.lost = self.back = self.missed = self.first = 0    # the internet: gone since, back since, failed pings in a row and when they began
        self.answers = False            # a ping was ever answered; some providers block them
        self.at, self.air = {}, set()   # the switch port of each device, and who is on the Wi-Fi
        self.seen, self.disk = {}, {}

    def uptime(self):
        return int(float(read("/proc/uptime", "0").split()[0] or 0))

    def system(self):
        v = [int(x) for x in read("/proc/stat").split("\n")[0].split()[1:9]] or [0] * 8
        busy, total = sum(v) - v[3] - v[4], sum(v)
        cpu = 0.0
        if self.cpu and total > self.cpu[1]:
            cpu = 100.0 * (busy - self.cpu[0]) / (total - self.cpu[1])
        self.cpu = (busy, total)
        m = {a: int(b) * 1024 for a, b in re.findall(r"(?m)^(\w+):\s+(\d+) kB", read("/proc/meminfo"))}
        free = m.get("MemAvailable", 0)
        mem = 100.0 * (1 - float(free) / m["MemTotal"]) if m.get("MemTotal") else 0
        return {"cpu": "%.1f" % cpu, "mem": "%.1f" % mem, "uptime": str(self.uptime())}, {
            "mem_total": m.get("MemTotal", 0), "mem_used": m.get("MemTotal", 0) - free, "mem_buffer": m.get("Buffers", 0),
            **dict(zip(("loadavg_1", "loadavg_5", "loadavg_15"), read("/proc/loadavg", "0 0 0").split()[:3]))}

    def behind(self):
        """{mac: port} of the switch, so that UniFi shows a client on the port it is plugged into. Wireless clients are not in the switch,
        but in the bridge of their network, behind the Wi-Fi interface."""
        now, self.air = {}, set()
        for e in jout("bridge", "-j", "fdb", "show") or []:
            if not e.get("mac") or "permanent" in (e.get("state"), *(e.get("flags") or [])) or e.get("mac", "")[1] in "13579bdf":
                continue
            if e.get("master") == "switch0" and not e["ifname"].startswith("switch0"):
                now[e["mac"]] = e["ifname"]
            elif (e.get("master") or "").startswith("br-") and not e["ifname"].startswith("switch0"):
                self.air.add(e["mac"])
        now = {m: p for m, p in now.items() if m not in self.air}
        self.at = {m: p for m, p in self.at.items() if m not in self.air}
        # the switch forgets a quiet device after five minutes; keep the port where it was last seen
        self.at = dict(list({**{m: p for m, p in self.at.items() if m not in now}, **now}.items())[-2000:])
        return self.at

    def port(self, dev):
        base = "/sys/class/net/%s/" % dev
        g = lambda n: int(read(base + "statistics/" + n, "0") or 0)
        up = read(base + "carrier", "0") == "1"
        try:
            speed = max(0, int(read(base + "speed", "0") or 0))
        except ValueError:
            speed = 0
        p = {"up": up, "speed": (speed or 1000) if up else 0, "full_duplex": read(base + "duplex", "full") != "half",
             "mac": read(base + "address", "00:00:00:00:00:00")}
        for k in ("rx_bytes", "tx_bytes", "rx_packets", "tx_packets", "rx_errors", "tx_errors", "rx_dropped", "tx_dropped"):
            p[k] = g(k)
        p["rx_multicast"] = g("multicast")
        now, old = time.time(), self.prev.get(dev)
        rx = tx = 0
        if old and now > old[0]:
            rx = max(0, p["rx_bytes"] - old[1]) / (now - old[0])
            tx = max(0, p["tx_bytes"] - old[2]) / (now - old[0])
        self.prev[dev] = (now, p["rx_bytes"], p["tx_bytes"])
        p.update({"rx_bytes-r": rx, "tx_bytes-r": tx, "bytes-r": rx + tx, "rx_rate": rx * 8, "tx_rate": tx * 8})
        return p

    def wan(self):
        w = jout("ubus", "call", "network.interface.wan", "status") or {}
        a = (w.get("ipv4-address") or [{}])[0]
        gw = [r["nexthop"] for r in w.get("route") or [] if r.get("target") == "0.0.0.0" and r.get("mask") == 0]
        w6 = jout("ubus", "call", "network.interface.wan6", "status") or {}
        v6 = [x["address"] for x in w6.get("ipv6-address") or []]
        dns = [d for d in (w.get("dns-server") or [])]
        return {"up": bool(w.get("up")) and bool(a), "ip": a.get("address", ""), "mask": a.get("mask", 32), "gateways": gw,
                "dns": dns, "uptime": w.get("uptime", 0) if w.get("up") else 0, "v6": v6, "device": w.get("l3_device", "")}

    @staticmethod
    def strays(proc="/proc", end=os.kill):
        """A DHCPv6 client whose netifd is gone (then procd is its parent) goes on, and keeps the name that the client of
        the new netifd needs: that one stops at once and is started again, several times a second. So the old one has to go."""
        gone = []
        for d in os.listdir(proc):
            if d.isdigit() and read("%s/%s/cmdline" % (proc, d)).split("\0")[0].split("/")[-1] == "odhcp6c" and \
                    re.search(r"(?m)^PPid:\s*1$", read("%s/%s/status" % (proc, d))):
                try:
                    end(int(d), signal.SIGTERM)
                    gone.append(int(d))
                except OSError:
                    pass
        return gone

    def route(self, ip):
        """The device through which this address is reached."""
        return ((jout("ip", "-j", "route", "get", ip) or [{}])[0] or {}).get("dev", "")

    def ping(self, targets=("1.1.1.1", "8.8.8.8")):
        """One ping; the last 20 make the latency and loss that UniFi shows."""
        for t in targets:
            m = re.search(r"time=([\d.]+)", out("ping", "-c", "1", "-W", "2", t, timeout=5))
            if m:
                break
        self.pings = (self.pings + [float(m.group(1)) if m else None])[-20:]
        self.missed, self.answers = 0 if m else self.missed + 1, self.answers or bool(m)
        if self.missed == 1:
            self.first = time.monotonic()

    def outage(self, wan):
        """(seconds without internet, seconds with it); one of them is None. The cable or the address can be gone, or nothing answers any more
        behind the modem."""
        now = time.monotonic()
        if not wan["up"] or self.answers and (self.missed >= MISSED or self.lost and self.missed):
            if not self.lost:
                self.lost = self.first if wan["up"] else now
                LOG.warning("the internet connection is lost%s", ": nothing answers any more" if wan["up"] else "")
            return max(1, int(now - self.lost)), None
        if self.lost:
            LOG.info("the internet connection is back, after %d s", now - self.lost)
            self.lost, self.back = 0, now
        return None, min(wan["uptime"], int(now - self.back))

    def latency(self):
        good = [p for p in self.pings if p is not None]
        n = len(self.pings) or 1
        return (max(1, int(round(sum(good) / len(good)))) if good else 0), 100.0 * len(good) / n

    def leases(self):
        res = []
        for line in read("/tmp/dhcp.leases").split("\n"):
            p = line.split()
            if len(p) >= 4 and p[0].isdigit() and re.match(r"^[0-9a-f:]{17}$", p[1]):
                res.append({"mac": p[1], "ip": p[2], "leaseExpiry": int(p[0]), **({"hostname": p[3]} if p[3] != "*" else {})})
        return res

    def traffic(self):
        """{mac: (download, upload)} from nlbwmon, which counts per client."""
        d = jout("nlbw", "-c", "json", "-g", "mac") or {}
        cols, res = d.get("columns") or [], {}
        if {"mac", "rx_bytes", "tx_bytes"} <= set(cols):
            i, r, t = cols.index("mac"), cols.index("rx_bytes"), cols.index("tx_bytes")
            for row in d.get("data") or []:
                res[row[i].lower()] = (row[r], row[t])
        return res

    def hosts(self, lans, leases):
        """The clients in the neighbour table, with their network, name and traffic."""
        names, vlans = {l["mac"]: l.get("hostname") for l in leases}, {n: v for n, _, v in lans}
        traffic, now, found = self.traffic(), time.time(), []
        there = jout("ip", "-j", "neigh", "show") or []
        if there:
            macs = {(e.get("lladdr") or "").lower() for e in there}
            self.seen = {m: t for m, t in self.seen.items() if m in macs}
        for e in there:
            m, st = (e.get("lladdr") or "").lower(), e.get("state") or []
            if e.get("dev") not in vlans or not m or ":" in e.get("dst", ":") or "FAILED" in st:
                continue
            if "STALE" not in st:
                first, last = self.seen.get(m, (now, now))
                self.seen[m] = (first if now - last <= 600 else now, now)
            first, last = self.seen.setdefault(m, (now, now))
            if now - last > 600:
                continue                # the kernel keeps such an entry for days, so it must not look new next time
            rx, tx = traffic.get(m, (0, 0))
            found.append({"mac": m, "ip": e["dst"], "vlan": vlans[e["dev"]], "age": int(now - last), "uptime": int(now - first),
                          "static": False, "rx_bytes": rx, "tx_bytes": tx, **({"hostname": names[m]} if names.get(m) else {})})
        return found


def addresses(ports):
    """{UniFi's port: MAC}. The ports share the addresses that the gateway and the access point go by; UniFi wants each its own, so they get made-up ones."""
    lan, out = ports["macs"]["lan"], {}
    for n, u in enumerate(sorted(ports["names"])):
        out[u] = "%02x%s%02x" % (int(lan[:2], 16) | 2, lan[2:-2], (int(lan[-2:], 16) + n) % 256)
    return out


def inform(st, state, ports, extras, ident):
    """The message of an adopted gateway. `state`: the agent's settings; `ident`: model, firmware, name; `extras`: from apply.build."""
    lans, wan_real, back = extras["lan"], extras["wan"], {n["dev"]: n["id"] for n in extras["networks"]}
    leases, wan = st.leases(), st.wan()
    sysstat, sys2 = st.system()
    lan_net = lans[0][1]
    latency, avail = st.latency()
    down, up = st.outage(wan)
    # UniFi writes "internet is down" and "is back" in its log when the one field makes place for the other
    online = {"uptime": up} if down is None else {"downtime": down}
    names, up_name = ports["names"], ports["wan_name"]
    clients, where, macs = st.hosts(lans, leases), st.behind(), addresses(ports)
    phys = [(u, dev, u == up_name) for u, dev in sorted(names.items())]
    pt, it = [], []
    for idx, (uname, dev, is_wan) in enumerate(phys, 1):
        p = dict(st.port(dev), mac=macs[uname])
        e = dict(p, port_idx=idx, name=uname, ifname=uname, media="GE" if p["speed"] >= 1000 or not p["speed"] else "FE", enable=True, is_uplink=is_wan)
        i = {"name": uname, "mac": p["mac"], "up": p["up"], "speed": p["speed"], "full_duplex": p["full_duplex"], "num_port": 1,
             "enable": True, **{k: p[k] for k in ("rx_bytes", "tx_bytes", "rx_packets", "tx_packets", "rx_errors", "tx_errors",
                                                 "rx_dropped", "tx_dropped", "rx_multicast")}}
        if is_wan:
            if wan["ip"]:
                i.update(ip=wan["ip"], netmask=mask(wan["mask"]), gateways=wan["gateways"], nameservers=wan["dns"], latency=latency)
                e.update(ip=wan["ip"], netmask=mask(wan["mask"]))
            if wan["v6"]:
                e["ipv6"] = wan["v6"]
        else:
            i.update(ip=str(lan_net.ip), netmask=str(lan_net.netmask))
            e["mac_table"] = [c for c in clients if where.get(c["mac"]) == dev]
        pt.append(e)
        it.append(i)
    nets = [{"name": back.get(n, n), "address": str(a), "addresses": [str(a)], "up": "true", "mac": ident["mac"], "l1up": "true", "autoneg": "true",
             "speed": "1000", "stats": {}, "mtu": "1500"} for n, a, _ in lans]
    routes = [{"pfx": str(a.network), "nh": [{"intf": back.get(n, n), "t": "C>*"}]} for n, a, _ in lans]
    if wan["gateways"]:
        routes.append({"pfx": "0.0.0.0/0", "nh": [{"intf": up_name, "metric": "1/0", "t": "S>*", "via": wan["gateways"][0]}]})
    monitor = {"target": "1.1.1.1", "type": "icmp", "availability": avail if down is None else 0, "latency_average": latency}
    return dict(ident, state=2, default=False, cfgversion=state.get("cfgversion", "?"), time=int(time.time()), uptime=st.uptime(),
                ip=str(lan_net.ip), netmask=str(lan_net.netmask), uplink=up_name, fw_caps=3, has_eth1=True, has_dpi=False,
                has_default_route_distance=True, has_dnsmasq_hostfile_update=True, has_vti=False, has_ssh_disable=True,
                selfrun_beacon=True, radius_caps=1, locating=bool(state.get("locating")), isolated=False,
                config_port_table=[{"ifname": u, "name": "WAN" if w else "LAN"} for u, _, w in phys],
                config_network_wan={"type": "dhcp"}, ipv4_active_leases=leases, port_table=pt, if_table=it, network_table=nets,
                routes=routes, udapi_version={"versionDetail": FEATURES}, sys_stats=sys2, **{
                    "system-stats": sysstat, "ddns-status": {"dyndns": []}, "uptime_stats": {"WAN": {
                        **online, "availability": monitor["availability"], "latency_average": latency, "time_period": 300,
                        "monitors": [monitor], "alerting_monitors": [dict(monitor)]}}})
