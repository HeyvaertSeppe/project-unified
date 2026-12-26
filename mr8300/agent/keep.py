"""Networks of the old gateway that UniFi leaves out.

The USG had a second LAN port with networks of its own (in UniFi: the network group LAN2). A Gateway Max has no such port, and UniFi does not say
so: it silently leaves these networks out of the settings that it sends. Everything in them would be cut off, the UniFi server too when it lives
there. So they are kept, with the settings that were read from the old gateway, until UniFi sends them itself."""
import copy
import ipaddress
import json

import setup


def udapi(cfg):
    u = cfg["udapi"]
    return json.loads(u) if isinstance(u, str) else u


def sent(u):
    """What UniFi has: ({VLAN}, [IPv4Network])."""
    vlans, nets = set(), []
    for i in u.get("interfaces") or []:
        if i["identification"]["type"] == "bridge":
            vlans.add(i["bridge"].get("id") or 1)
            nets += [ipaddress.ip_interface(a["cidr"]).network for a in i.get("addresses") or [] if a.get("version") == "v4" and a.get("cidr")]
    return vlans, nets


def key(n):
    return "%s/%s" % (n.get("vlan") or 1, n.get("cidr") or "")


def missing(plan, u, gone=()):
    """The networks of the old gateway that are not in UniFi's settings. `gone`: those that UniFi did have once, or that somebody removed here."""
    vlans, nets = sent(u)
    if not nets:
        return []
    out = []
    for n in (plan or {}).get("networks") or []:
        lan = ipaddress.ip_interface(n["cidr"]).network if n.get("cidr") else None
        if n.get("vlan") and n["vlan"] not in vlans and key(n) not in gone and not (lan and any(lan.overlaps(x) for x in nets)):
            out.append(n)
    return out


def add(cfg, plan, nets):
    """UniFi's settings with these networks in them, the way UniFi writes its own."""
    if not nets:
        return cfg
    u = copy.deepcopy(udapi(cfg))
    side = {"interfaces": [], "services": {"dnsForwarder": {}}}
    setup.lan_side(side, nets, ["eth0"], {})
    new = {n["vlan"] for n in nets}
    u["interfaces"] += [i for i in side["interfaces"] if i["identification"]["type"] in ("vlan", "bridge")]
    own = {p: v for p, v in (plan.get("port_vlan") or {}).items() if v in new}
    for i in u["interfaces"]:
        for p in (i.get("switch") or {}).get("ports") or []:
            if (p.get("pvid") or 1) != 1:
                continue                # somebody chose in UniFi what this port is for
            v = own.get(p["interface"]["id"])
            p["vid"] = sorted((set(p.get("vid") or []) | new) - {1, v})         # not the main network with a tag; see setup.lan_side
            p["pvid"] = v or 1
    s = u.setdefault("services", {})
    s["dhcpServers"] = (s.get("dhcpServers") or []) + side["services"]["dhcpServers"]
    s.setdefault("dnsForwarder", {}).setdefault("listenInterfaces", []).extend(side["services"]["dnsForwarder"]["listenInterfaces"])
    live = [n for n in nets if n.get("cidr")]
    if (s.get("mdns") or {}).get("enabled"):
        s["mdns"].setdefault("interfaces", []).extend({"id": "br%d" % n["vlan"]} for n in live if n.get("mdns"))
    sets = {x["identification"]["name"]: x for x in u.get("firewall/sets") or []}
    chains = {x["config"]["name"]: x for x in u.get("firewall/filter") or []}

    def rule(chain, r, first=False):
        rules = chains[chain]["rules"] = chains[chain].get("rules") or []
        rules.insert(0 if first else len(rules), dict(r, ipVersion=r.get("ipVersion", "both")))
    number = 31000
    for n in live:
        x, br, kind = str(ipaddress.ip_interface(n["cidr"]).network), {"id": "br%d" % n["vlan"]}, "GUEST" if n.get("guest") else "LAN"
        for name in ("local_network", "guest_network" if n.get("guest") else "corporate_network"):
            if name in sets:
                sets[name]["entries"] = (sets[name].get("entries") or []) + [x]
        for parent, word, side_ in (("INPUT", "LOCAL", "inInterface"), ("FORWARD_IN", "IN", "inInterface"), ("FORWARD_OUT", "OUT", "outInterface")):
            number += 1
            if parent in chains and "%s_%s" % (kind, word) in chains:
                rule(parent, {"id": number, "target": "%s_%s" % (kind, word), side_: br})
        if kind == "LAN" and "LAN_IN" in chains:
            for on, what, to in ((n.get("offline"), "no internet for %s", "!local_network"), (n.get("apart"), "%s is kept apart", "local_network")):
                if on and "local_network" in sets:
                    number += 1
                    rule("LAN_IN", {"id": number, "target": "DROP", "description": what % n["name"], "source": {"address": x},
                                    "destination": {"sets": [to]}, "ipVersion": "v4only"}, True)
    return dict(cfg, udapi=u)
