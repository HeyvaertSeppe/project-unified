"""python3 tests/test_mr8300.py      The gateway half of the Linksys MR8300. As root, nft itself also judges the firewall rules."""
import http.client
import http.server
import ipaddress
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = os.path.join(HERE, "..", "mr8300", "agent")
sys.path.insert(0, AGENT)
sys.dont_write_bytecode = True
import agent
import apply
import discovery
import nft
import road
import setup
import stats
import takeover
import web

NFT = shutil.which("nft") if os.geteuid() == 0 else None
WAN, LAN, OLD = "24:f5:a2:00:00:10", "24:f5:a2:00:00:11", "02:18:d6:00:00:00"


def ports(**kw):
    with open(AGENT + "/ports.json") as f:
        return dict(json.load(f), macs={"wan": WAN, "lan": LAN}, **kw)


def controller(**kw):
    """What the controller of a home with a USG gives, in short."""
    d = {n: [] for n in ("rest/networkconf", "rest/portforward", "rest/routing", "rest/firewallrule", "rest/firewallgroup", "rest/user", "rest/wlanconf",
                         "rest/setting", "rest/dynamicdns", "stat/device", "static-dns", "trafficrules", "trafficroutes", "firewall-policies")}
    d["stat/device"] = [{"type": "ugw", "model": "UGW3", "name": "Old", "mac": "02:18:d6:00:00:01", "state": 1, "wan1": {"mac": OLD}}]
    lan = {"networkgroup": "LAN", "dhcpd_enabled": True}
    d["rest/networkconf"] = [
        {"_id": "w", "purpose": "wan", "name": "Internet", "wan_networkgroup": "WAN", "wan_type": "dhcp"},
        dict(lan, _id="a", purpose="corporate", name="Home", ip_subnet="192.168.1.1/24", dhcpd_start="192.168.1.50", dhcpd_stop="192.168.1.199", domain_name="home.lan"),
        dict(lan, _id="b", purpose="corporate", name="Kids", vlan_enabled=True, vlan=20, ip_subnet="10.20.0.1/24", dhcpd_start="10.20.0.10", dhcpd_stop="10.20.0.99"),
        dict(lan, _id="c", purpose="guest", name="Guests", vlan_enabled=True, vlan=30, ip_subnet="10.30.0.1/24", dhcpd_start="10.30.0.10", dhcpd_stop="10.30.0.99"),
        {"_id": "d", "purpose": "vlan-only", "name": "IoT", "vlan_enabled": True, "vlan": 40}]
    d["rest/portforward"] = [{"name": "web", "enabled": True, "pfwd_interface": "wan", "src": "any", "dst_port": "8080", "fwd": "192.168.1.60", "fwd_port": "80", "proto": "tcp"}]
    d["rest/user"] = [{"mac": "02:00:00:00:00:60", "name": "Server", "use_fixedip": True, "fixed_ip": "192.168.1.60", "network_id": "a"}]
    d.update(kw)
    return d


class Unifi(http.server.BaseHTTPRequestHandler):
    """The outside of a controller: the classic one, or UniFi OS (Server), which shows its page at every address that it does not know."""
    os, up, code, page, data, log = True, True, "", "<title>UniFi OS</title>", {}, []

    def say(self, status, what, **head):
        b = what.encode() if isinstance(what, str) else json.dumps(what).encode()
        self.send_response(status)
        for k, v in dict({"Content-Length": len(b)}, **head).items():
            self.send_header(k.replace("_", "-"), str(v))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path, ok = self.path, "TOKEN=x.y.z" in (self.headers.get("Cookie") or "") or not self.os
        self.log.append(path)
        if self.os and path.startswith("/proxy/network/"):
            path = path[len("/proxy/network"):]
        elif self.os:
            return self.say(200, self.page)
        if path == "/status":
            return self.say(200, {"meta": dict({"rc": "ok"}, **({} if self.up else {"up": False})), "data": []}) if ok or self.open_status else self.say(401, {"error": {"code": 401}})
        if not ok:
            return self.say(401, {"error": {"code": 401, "message": "Unauthorized"}})
        if path == "/api/self/sites":
            return self.say(200, {"meta": {"rc": "ok"}, "data": [{"name": "default", "desc": "Home"}]})
        rows = self.data.get(path.split("/default/")[-1])
        return self.say(200, rows if path.startswith("/v2/") else {"meta": {"rc": "ok"}, "data": rows}) if rows is not None else self.say(404, {})

    open_status = True

    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        self.log.append(self.path)
        if self.path.endswith("/logout"):
            return self.say(200, "")
        if self.path != ("/api/auth/login" if self.os else "/api/login"):
            return self.say(200, self.page) if self.os else self.say(404, {})
        if (b["username"], b["password"]) != ("admin", "right"):
            return self.say(403, {"code": "AUTHENTICATION_FAILED_INVALID_CREDENTIALS", "message": "Invalid username or password"}) if self.os else \
                self.say(400, {"meta": {"rc": "error", "msg": "api.err.Invalid"}, "data": []})
        if self.code and not (b.get("token") == self.code and "UBIC_2FA=abc" in (self.headers.get("Cookie") or "")):
            return self.say(499, {"code": "MFA_AUTH_REQUIRED", "data": {"mfaCookie": "UBIC_2FA=abc; Path=/; HttpOnly"}})
        if self.os:
            return self.say(200, {"username": "admin"}, Set_Cookie="TOKEN=x.y.z; path=/; samesite=none; secure; httponly; partitioned", X_CSRF_Token="t")
        self.say(200, {"meta": {"rc": "ok"}, "data": []}, Set_Cookie="unifises=s; Path=/; Secure; HttpOnly")

    def log_message(self, *a):
        pass


class Mr8300(unittest.TestCase):
    def unifi(self, **kw):
        """-> what the box reads from such a controller, or the sentence for the person; and what it asked for."""
        kind = type("Kind", (Unifi,), dict({"data": controller(), "log": []}, **kw))
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-subj", "/CN=unifi", "-days", "2",
                            "-keyout", d + "/k", "-out", d + "/c"], check=True, capture_output=True)
            s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), kind)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(d + "/c", d + "/k")
            s.socket = ctx.wrap_socket(s.socket, server_side=True)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        try:
            return takeover.read("127.0.0.1:%d" % s.server_port, "admin", self.password, self.code), kind.log
        except takeover.Refused as exc:
            return str(exc), kind.log
        finally:
            s.shutdown()
            s.server_close()

    password, code = "right", ""

    def test_reads_from_every_kind_of_unifi(self):
        for kw in ({"os": False}, {}, {"open_status": False}):      # classic, UniFi OS, and UniFi OS that says nothing before the sign-in
            p, log = self.unifi(**kw)
            self.assertIsInstance(p, dict, p)
            self.assertEqual([n["name"] for n in p["networks"]], ["Home", "Kids", "Guests", "IoT"])
            self.assertEqual(len([x for x in log if x.endswith("/login")]), 1, log)

    def test_says_what_is_wrong_with_the_sign_in(self):
        self.assertIn("still starting", self.unifi(up=False)[0])
        self.assertIn("asks for a code", self.unifi(code="123456")[0])
        self.code = "123456"
        self.assertIsInstance(self.unifi(code="123456")[0], dict)
        self.password, self.code = "wrong", ""
        for os_ in (True, False):
            said, log = self.unifi(os=os_)
            self.assertIn("does not accept this name and password", said)
            self.assertEqual(len([x for x in log if x.endswith("/login")]), 1, log)     # one wrong try, not three: UniFi counts them
        s = socket.socket()
        s.bind(("127.0.0.1", 0))        # taken, but nobody listens
        with self.assertRaisesRegex(takeover.Refused, "Nothing answers at 127.0.0.1.*refused"):
            takeover.read("127.0.0.1:%d" % s.getsockname()[1], "admin", "x")
        s.close()

    def judge(self, files):
        if NFT:
            for k in [k for k in files if k.endswith("firewall-safe.nft")]:
                r = subprocess.run([NFT, "-c", "-f", "-"], input=files[k], capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr[:600])

    def test_first_start(self):
        files, notes, extras = apply.build(setup.config({}, ports()), ports())
        self.assertIn("192.168.77.1", files["/etc/config/network"])
        # without this line OpenWrt refuses every update of an MR8300: the kernel's place in the flash was made larger
        self.assertIn("option compat_version '2.0'", files["/etc/config/system"])
        self.judge(files)

    def test_takes_over(self):
        plan = takeover.plan(controller())
        self.assertEqual((plan["from"]["name"], plan["from"]["online"], plan["wan_mac"]), ("Old", True, OLD))
        self.assertEqual([(n["name"], n["vlan"], n["cidr"]) for n in plan["networks"]],
                         [("Home", None, "192.168.1.1/24"), ("Kids", 20, "10.20.0.1/24"), ("Guests", 30, "10.30.0.1/24"), ("IoT", 40, None)])
        p = ports()
        p["macs"]["wan"] = OLD
        files, notes, extras = apply.build(setup.config(plan, p), p)
        net, dns, fw = files["/etc/config/network"], "".join(v for k, v in files.items() if k.endswith("dnsmasq.conf")), "".join(
            v for k, v in files.items() if k.endswith("firewall.nft"))
        for want in ("192.168.1.1", "10.20.0.1", "10.30.0.1", OLD, "br-uow40"):
            self.assertIn(want, net)
        for want in ("192.168.1.50", "10.20.0.99", "02:00:00:00:00:60", "home.lan"):
            self.assertIn(want, dns)
        self.assertIn("192.168.1.60", fw)
        self.assertEqual(sorted(str(a[1]) for a in extras["lan"]), ["10.20.0.1/24", "10.30.0.1/24", "192.168.1.1/24"])
        self.judge(files)

    def test_pppoe_needs_its_password(self):
        d = controller()
        d["rest/networkconf"][0].update(wan_type="pppoe", wan_username="someone@provider", wan_vlan_enabled=True, wan_vlan=6)
        plan = takeover.plan(d)
        self.assertEqual((plan["wan"], plan["wan_vlan"], plan["missing"]), ("pppoe", 6, ["pppoe"]))
        plan["pppoe_password"] = "very secret"
        self.assertNotIn("very secret", json.dumps(takeover.public(plan)))
        files, _, _ = apply.build(setup.config(plan, ports()), ports())
        self.assertIn("option proto 'pppoe'", files["/etc/config/network"])

    def test_no_network_is_refused(self):
        d = controller()
        d["rest/networkconf"] = d["rest/networkconf"][:1]
        with self.assertRaises(takeover.Refused):
            takeover.plan(d)

    def test_addresses_in_unifi(self):
        """The gateway goes by the address that switches hear (LAN side); no port has the address of one of the two devices."""
        own = stats.addresses(ports())
        self.assertEqual(sorted(own), ["eth0", "eth1", "eth2", "eth3", "eth4"])
        self.assertEqual(len(set(own.values()) | {WAN, LAN}), 7)

    def box(self, controller_ip="10.0.2.9", behind=""):
        """An adopted box, with a machine that only writes files. `behind`: the device through which the controller is reached."""
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        d = root + "/etc/gateway"
        os.makedirs(d + "/state")
        with open(d + "/ports.json", "w") as f:
            json.dump(ports(), f)

        class Machine(apply.System):
            def check(self, files):
                pass

            def load(self, *a):
                pass

        class Numbers(stats.Stats):
            way = behind

            def wan(self):
                return dict(stats.Stats.wan(self), ip="10.0.1.60", mask=24, up=True, device="wan")

            def route(self, ip):
                return self.way
        a = agent.Agent(Machine(root), d + "/state")
        a.stats = Numbers()
        a.start()
        a.s.update(key="0" * 31 + "1", inform_url="http://%s:8080/inform" % controller_ip)
        return a

    def sent(self, *nets):
        return setup.config({"networks": [{"name": "N%d" % n, "vlan": n if n > 1 else None, "cidr": "10.0.%d.1/24" % n, "dhcp": {}} for n in nets]}, ports())

    def again(self, a):
        """The same after a restart."""
        b = agent.Agent(a.applier.sys, a.dir)
        b.stats = a.stats
        return b

    def test_waits_for_its_place(self):
        """Behind the old gateway, with the controller in another VLAN than the internet port: these settings would cut it off."""
        a = self.box(behind="wan")
        self.assertFalse(a.provision(self.sent(1, 2), "v1"))
        self.assertIsNone(a.pending)
        self.assertIn("10.0.2.0/24", a.error)
        self.assertEqual((a.stage, a.s["waiting"], a.s["refused"]), ("start", True, ""))
        # the cables move: it uses what UniFi sent, although nothing was read from the old gateway, and UniFi is content
        a.do({"do": "switch"})
        a.work()
        self.assertEqual((a.stage, sorted(str(x[1]) for x in a.applier.extras["lan"])), ("active", ["10.0.1.1/24", "10.0.2.1/24"]))
        a.stats.way = "br-uow2"
        self.assertTrue(a.provision(self.sent(1, 2), "v1"))
        a.confirm()
        self.assertEqual((a.stage, a.s["cfgversion"], a.s["waiting"], a.s["takeover"], a.error), ("unifi", "v1", False, "done", None))
        # a controller elsewhere, or a box in a site with other addresses, does not wait
        for ip in ("192.0.2.1", "10.0.3.9"):
            self.assertTrue(self.box(ip, "wan").provision(self.sent(1, 2), "v1"), ip)

    def test_tries_again(self):
        a = self.box()
        self.assertTrue(a.provision(self.sent(1), "v1"))
        a.pending = (0,) + a.pending[1:]
        a.contact = "no contact with 10.0.2.9: timed out"
        a.check_pending()
        self.assertIn("could not be reached any more (no contact with 10.0.2.9: timed out)", a.error)
        self.assertFalse(a.provision(self.sent(1), "v1"))
        self.assertTrue(500 < a.next_try() <= 600)
        self.assertTrue(self.again(a).error)            # the page still says it after a restart
        a.again = 0
        self.assertTrue(a.provision(self.sent(1), "v1"))
        a.confirm()
        self.assertEqual((a.error, a.s["refused"], a.next_try()), (None, "", -1))
        # what an older version could not do, the next one tries at once
        a.refuse("v2", "why", agent.AGAIN)
        with open(a.dir + "/version", "w") as f:
            f.write("9.9.9")
        self.addCleanup(setattr, agent, "SOFTWARE", agent.SOFTWARE)
        agent.SOFTWARE = a.dir + "/version"
        b = self.again(a)
        self.assertEqual((b.error, b.s["refused"]), (None, ""))

    def test_nonsense_is_said_and_not_loaded(self):
        a = self.box()
        for bad in ({}, {"udapi": "{"}, {"udapi": {}}, []):
            self.assertFalse(a.provision(bad, "v%s" % bad))
            self.assertIn("not in use", a.error)
        for _ in range(5):
            a.refuse("v", "why", agent.AGAIN)
        self.assertLess(a.next_try(), 86401)            # goes on, once a day
        for _ in range(5):
            a.refuse("w", "why", agent.CUT)
        self.assertEqual(a.next_try(), -1)              # costs network each time: not for ever

    def test_reports_without_numbers(self):
        """UniFi hears from it also when a number of this machine cannot be read, and any answer proves that the way is there."""
        a = self.box()
        self.assertTrue(a.provision(self.sent(1), "v1"))
        a.stats.leases = lambda: 1 / 0
        a.s["inform_url"], a.pings = "http://127.0.0.1:8080/inform", 0
        self.assertEqual(a.message()[1]["cfgversion"], "?")
        post = agent.inform.post
        self.addCleanup(setattr, agent.inform, "post", post)
        agent.inform.post = lambda *a, **k: (503, b"")
        a.stats.ping = lambda *a: None
        a.pending = a.pending[:3] + (time.monotonic() - agent.SETTLE,)
        a.cycle()
        self.assertEqual((a.pending, a.s["cfgversion"]), (None, "v1"))

    def test_outage(self):
        """UniFi writes "internet is down" when `uptime` makes place for `downtime`, and "is back" the other way round. A provider that blocks pings is no outage."""
        clock, answers, wan = [1000.0], [True], {"up": True, "uptime": 900}
        for n, f in (("time", type("T", (), {"monotonic": staticmethod(lambda: clock[0]), "time": time.time})), ("out", lambda *a, **k: "time=5.0 ms" if answers[0] else "")):
            self.addCleanup(setattr, stats, n, getattr(stats, n))
            setattr(stats, n, f)

        def later(s, n, ping=True, **w):
            for _ in range(n):
                clock[0] += 15
                answers[0] = ping
                s.ping()
            wan.update(w)
            return s.outage(wan)
        s = stats.Stats()
        self.assertEqual(later(s, 1), (None, 900))
        self.assertEqual(later(s, 2, False), (None, 900), "two lost pings are no outage")
        self.assertEqual(later(s, 1, False), (30, None), "the modem has no line")
        self.assertEqual(later(s, 30, False), (480, None))
        self.assertEqual(later(s, 1), (None, 0))
        self.assertEqual(later(s, 2), (None, 30))
        self.assertEqual(later(s, 0, up=False), (1, None), "the cable is out")
        self.assertEqual(later(s, 1, False), (15, None))
        self.assertEqual(later(s, 1, True, up=True, uptime=4), (None, 0))
        s = stats.Stats()
        self.assertEqual(later(s, 40, False), (None, 4), "pings were never answered")
        self.assertEqual(later(s, 1, False, up=False), (1, None))
        self.assertEqual(later(s, 1, False, up=True), (None, 0))

    def test_answers_wifiman(self):
        """WiFiman asks in version 1 and 2 of the protocol, takes field 0x0C as the model and 0x0B as the name."""
        a = self.box()
        me, home = a.who(), [ipaddress.ip_network("10.0.2.0/24")]
        for q in (b"\1\0\0\0", b"\2\0\0\0", b"\2\x08\0\0"):
            r = discovery.answer(q, "10.0.2.9", "10.0.2.1", home, me)
            self.assertEqual((r[0], int.from_bytes(r[2:4], "big")), (q[0], len(r) - 4))
            f, i = {}, 4
            while i < len(r):
                n = int.from_bytes(r[i + 1:i + 3], "big")
                f[r[i]] = r[i + 3:i + 3 + n]
                i += 3 + n
            self.assertEqual((f[0x0C], f[0x17], f[0x02][6:]), (b"UXGB", b"\0\0\0\0", bytes((10, 0, 2, 1))))
            self.assertEqual((f[1], f[0x10]), (bytes.fromhex(LAN.replace(":", "")), b"\x90\xa6"))
            self.assertTrue(f[0x03].startswith(b"UXGB.v6."))
        for q, who in ((b"\1\0\0\0", "203.0.113.5"), (b"\2\6\0\0", "10.0.2.9"), (b"\1\0", "10.0.2.9"), (b"\1\0\0\5hello", "10.0.2.9")):
            self.assertIsNone(discovery.answer(q, who, "10.0.2.1", home, me))

    def lan2(self):
        """A box that took over from a USG with a second LAN port: UniFi leaves the networks of that port out for a Gateway Max."""
        a = self.box("10.0.2.9")
        plan = {"from": {"name": "USG", "model": "UGW3"}, "networks": [
            {"name": "Default", "vlan": None, "cidr": "10.0.1.1/24", "dhcp": {}}, {"name": "Office", "vlan": 4000, "lan2": True, "cidr": "10.0.3.1/24", "dhcp": {}},
            {"name": "Servers", "vlan": 2, "cidr": "10.0.2.1/24", "dhcp": {"start": "10.0.2.100", "stop": "10.0.2.150"}, "apart": True},
            {"name": "Visitors", "vlan": 7, "cidr": "10.0.7.1/24", "dhcp": {}, "guest": True}], "port_vlan": {"eth1": 4000}, "rules": [], "forwards": [], "routes": [], "dns_records": [], "groups": []}
        a.write("takeover.json", plan)
        a.s["takeover"] = "active"
        a.save()
        b = self.again(a)
        b.start()
        b.s.update(key="0" * 31 + "1", inform_url="http://10.0.2.9:8080/inform")
        return b

    def test_keeps_what_unifi_leaves_out(self):
        a = self.lan2()
        self.assertTrue(a.provision(self.sent(1), "v1"))
        a.confirm()
        self.assertTrue(a.provision(self.sent(1), "v1"))        # once more, before UniFi has heard that they are in use
        self.assertIsNone(a.pending)
        have = lambda: sorted((v, str(n)) for _, n, v in a.applier.extras["lan"])
        self.assertEqual(have(), [(1, "10.0.1.1/24"), (2, "10.0.2.1/24"), (7, "10.0.7.1/24"), (4000, "10.0.3.1/24")])
        port = {p["dev"]: (p["own"], p["tagged"]) for p in a.applier.extras["ports"].values() if p["on"]}
        self.assertEqual((port["lan1"], port["lan2"]), ((1, [2, 7, 4000]), (4000, [2, 7])))
        files = apply.build(a.config(), a.ports)[0]
        self.assertIn("10.0.2.100", files["/etc/gateway/dnsmasq.conf"])
        self.assertIn("Servers is kept apart", files["/etc/gateway/firewall.nft"])
        self.assertEqual([n["name"] for n in a.status()["networks"] if n["kept"]], ["Servers", "Visitors", "Office"])
        # it comes back so after a restart; what is stored is what UniFi sent
        self.assertNotIn("10.0.2.1/24", json.dumps(a.read_json("unifi.json")))
        b = self.again(a)
        b.start()
        self.assertEqual(len(b.applier.extras["lan"]), 4)
        # UniFi has one of them now, and later no more: then somebody removed it there, and it goes here too
        self.assertTrue(a.provision(self.sent(1, 2), "v2"))
        a.confirm()
        self.assertEqual([n["name"] for n in a.left_out()], ["Office", "Visitors"])
        a.s["inform_url"] = "http://10.0.1.9:8080/inform"           # with the controller in that network it would not go along with this
        self.assertTrue(a.provision(self.sent(1), "v3"))
        self.assertEqual([v for v, _ in have()], [1, 7, 4000])
        a.confirm()
        # or somebody removes it on the page
        self.assertRaises(takeover.Refused, a.do, {"do": "remove", "id": "br0"})
        a.do({"do": "remove", "id": "br7"})
        a.work()
        self.assertEqual([v for v, _ in have()], [1, 4000])

    def test_does_not_cut_the_branch_it_sits_on(self):
        """Settings that would certainly cut off the controller are not even tried, and it says what is wrong with them."""
        a = self.lan2()
        a.s["gone"] = ["2/10.0.2.1/24"]
        self.assertFalse(a.provision(self.sent(1), "v1"))
        self.assertIsNone(a.pending)
        self.assertIn("no network 10.0.2.0/24 (VLAN 2)", a.error)
        new = apply.build(self.sent(1, 2), ports())[2]
        now = a.applier.extras
        self.assertEqual(road.lost("10.0.2.9", "lan1", now, new), "")
        new["ports"]["eth0"].update(tagged=[])
        self.assertIn("lan1 of this router does not carry VLAN 2", road.lost("10.0.2.9", "lan1", now, new))
        self.assertEqual(road.lost("10.0.2.9", "lan3", now, new), "")
        new["ports"]["eth0"].update(on=False)
        self.assertIn("lan1 of this router is off", road.lost("10.0.2.9", "lan1", now, new))
        self.assertEqual(road.lost("192.0.2.1", None, now, new), "")

    def neighbours(self, answer):
        """answer: {ip: mac} of who is awake; all behind lan1."""
        self.addCleanup(setattr, road, "neighbours", road.neighbours)
        road.neighbours = lambda dev, lan, first=(), wait=2: dict(answer)
        stats.Stats.behind, old = lambda s: {m: "lan1" for m in answer.values()}, stats.Stats.behind
        self.addCleanup(setattr, stats.Stats, "behind", old)

    def test_update_from_unifi(self):
        """A newer version of ours: the access point half gets the word. None: UniFi hears that Ubiquiti's is installed. Off: nothing is installed."""
        a = self.box()[0] if isinstance(self.box(), tuple) else self.box()
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        names = agent.UPDATE_KNOWN, agent.UPDATE_OWN, agent.UPDATE_NOW
        self.addCleanup(lambda: [setattr(agent, k, v) for k, v in zip(("UPDATE_KNOWN", "UPDATE_OWN", "UPDATE_NOW"), names)])
        agent.UPDATE_KNOWN, agent.UPDATE_OWN, agent.UPDATE_NOW = d + "/known", d + "/own", d + "/now"
        run, mode = apply.run, ["offer"]
        self.addCleanup(setattr, apply, "run", run)
        apply.run = lambda cmd, *x, **k: mode[0] + "\n" if cmd[-1] == "unifi-openwrt.main.update" else run(cmd, *x, **k)
        with open(d + "/own", "w") as f:
            f.write("1.0.9\n")
        ask = {"_type": "upgrade", "version": "7.1.2.12345", "url": ""}
        for new, how, real in ((None, "offer", False), ("1.0.9", "offer", False), ("1.0.10", "off", False), ("1.0.10", "offer", True)):
            if new:
                with open(d + "/known", "w") as f:
                    json.dump({"new": {"version": new}}, f)
            mode[0], a.s["firmware"] = how, ""
            a.handle(ask)
            self.assertEqual((os.path.exists(d + "/now"), a.s["firmware"]), (real, "" if real else "7.1.2.12345"), (new, how))

    def test_controller_goes_to_sleep(self):
        """The server is switched off right after a change: its neighbours answer, so the change was not to blame, and stays."""
        awake = {"10.0.2.9": "02:00:00:00:00:09", "10.0.2.5": "02:00:00:00:00:05"}
        self.neighbours(awake)
        a = self.lan2()
        self.assertTrue(a.provision(self.sent(1, 2), "v1"))
        del awake["10.0.2.9"]
        a.pending = (0,) + a.pending[1:]
        a.check_pending()
        self.assertEqual((a.error, a.s["cfgversion"], a.s["refused"]), (None, "v1", ""))
        # nobody answers any more: that was the change
        self.assertTrue(a.provision(self.sent(1, 2, 5), "v2"))
        awake.clear()
        a.pending = (0,) + a.pending[1:]
        a.check_pending()
        self.assertEqual((a.s["cfgversion"], a.s["refused"]), ("v1", "v2"))
        self.assertIn("settings v2", a.status()["report"])
        self.assertNotIn("password", a.status()["report"])
        # but when the controller stays away with the former settings too, it was asleep: v2 gets another chance when it wakes up
        a.heard()
        self.assertTrue(a.next_try() > 500)
        a.undone = time.monotonic() - 3600
        a.heard()
        self.assertEqual(a.next_try(), 0)
        self.assertTrue(a.provision(self.sent(1, 2, 5), "v2"))
        # one answer right after a change proves nothing yet
        a.heard()
        self.assertTrue(a.pending)
        self.assertTrue(a.provision(self.sent(1, 2, 5), "v2"))
        a.pending = a.pending[:3] + (0,)
        a.heard()
        self.assertEqual((a.pending, a.s["cfgversion"], a.s["proven"]), (None, "v2", "v2"))

    def test_silent_controller_changes_nothing(self):
        """Off for the night, also with a restart in that night: the same settings stay, and the page knows since when."""
        awake = {"10.0.2.5": "02:00:00:00:00:05"}
        self.neighbours(awake)
        a = self.lan2()
        self.assertTrue(a.provision(self.sent(1, 2), "v1"))
        a.confirm()
        b = self.again(a)
        b.start()
        before = b.read_json("unifi.json")
        b.silence()
        b.doubt = 1
        b.second_thoughts()
        s = b.status()
        self.assertEqual((b.former, s["others"], s["error"], b.read_json("unifi.json")), (0, 1, None, before))
        self.assertGreaterEqual(s["away"], 0)
        b.heard()
        self.assertEqual((b.away, b.status()["away"]), (0, 0))

    def test_way_back_from_settings_of_an_older_version(self):
        """1.0.2 called settings good after one answer. If nothing at all answers with them, those of the old gateway are tried once."""
        awake = {}
        self.neighbours(awake)
        a = self.lan2()
        self.assertTrue(a.provision(self.sent(1, 2), "v1"))
        a.confirm()
        for back in (False, True):
            a.s["proven"] = ""
            a.save()
            b = self.again(a)
            b.start()
            self.assertTrue(b.doubt)
            b.away_t = 0
            b.silence()
            b.doubt = 1
            b.second_thoughts()
            self.assertTrue(b.former)
            if back:
                b.heard()
                self.assertEqual((b.s["refused"], b.s["takeover"], b.own, len(b.applier.extras["lan"])), ("v1", "active", False, 4))
            else:
                b.former = 1
                b.second_thoughts()
                self.assertEqual((b.s["refused"], b.own, b.s["proven"]), ("", True, "v1"))

    def test_slow_is_not_wrong(self):
        self.assertEqual(apply.run(["sleep", "5"], timeout=0.2), "")
        with self.assertRaises(RuntimeError):
            apply.run(["sleep", "5"], timeout=0.2, check=True)

    def test_old_dhcpv6_client_goes(self):
        import signal
        with tempfile.TemporaryDirectory() as d:
            for pid, name, parent in ((3700, "odhcp6c", 1), (11613, "odhcp6c", 2100), (900, "/sbin/procd", 1), (4000, "/usr/sbin/odhcp6c", 1)):
                os.mkdir("%s/%d" % (d, pid))
                open("%s/%d/cmdline" % (d, pid), "w").write(name + "\0-s\0/lib/netifd/dhcpv6.script\0wan\0")
                open("%s/%d/status" % (d, pid), "w").write("Name:\tx\nPPid:\t%d\nUid:\t0\n" % parent)
            os.mkdir(d + "/net")
            done = []
            self.assertEqual(sorted(stats.Stats.strays(d, lambda p, s: done.append((p, s)))), [3700, 4000])
            self.assertEqual(sorted(done), [(3700, signal.SIGTERM), (4000, signal.SIGTERM)])

    def test_firewall_lets_answers_in(self):
        fw = [v for k, v in apply.build(self.sent(1, 2), ports())[0].items() if k.endswith("firewall-safe.nft")][0]
        chain = fw[fw.index("chain input {"):]
        self.assertLess(chain.index("established"), chain.index("jump c_INPUT"))
        # the questions that the ad blocker's table sends to its ports, before UniFi's rules for guests drop them
        self.assertLess(chain.index("dport 5300-5331 ct original proto-dst 53 accept"), chain.index("jump c_INPUT"))
        # and what twostep.go sends to its own, but nobody who tries that port
        self.assertLess(chain.index("tcp dport 5340 ct status dnat accept"), chain.index("jump c_INPUT"))

    def test_fast_path_knows_the_networks(self):
        def path(c):
            f = apply.build(c, ports())[0]
            return f[[k for k in f if k.endswith("/fastpath")][0]].split(), "flowtable fast" in f[[k for k in f if k.endswith("/firewall.nft")][0]]
        c = self.sent(1, 2)
        devs, there = path(c)
        self.assertTrue(there and len(devs) > 1 and all(d.startswith(("switch0.", "br-")) for d in devs), devs)
        # smart queues must see every packet
        c["udapi"]["qos/ip"] = {"global": {"enabled": True}}
        self.assertEqual(path(c), ([], False))

    def test_work_over_all_cores(self):
        """Internet -> Wi-Fi was the work of one core: its interrupts and OpenWrt's own choice for the ethernet were both core 0."""
        irqs = {30: "c080000.ethernet:txq0", 31: "c080000.ethernet:rxq0", 32: "c080000.ethernet:txq4", 33: "c080000.ethernet:rxq2", 34: "c080000.ethernet:txq8",
                35: "c080000.ethernet:rxq4", 36: "c080000.ethernet:txq12", 37: "c080000.ethernet:rxq6", 50: "ath10k_ahb", 51: "ath10k_ahb", 60: "ath10k_pci", 61: "bam_dma"}
        hw = {50: 200, 51: 201}
        with tempfile.TemporaryDirectory() as d:
            def put(name, text):
                os.makedirs(os.path.dirname(d + name), exist_ok=True)
                open(d + name, "w").write(text + "\n")
            put("/proc/interrupts", "           CPU0       CPU1       CPU2       CPU3\n" + "\n".join(
                "%3d:     201201          0          0        201     GIC-0 %3d Level     %s" % (n, hw.get(n, 90 + n), name) for n, name in irqs.items()) + "\nIPI0:          0          0          0          0  CPU wakeup interrupts")
            for n in irqs:
                put("/proc/irq/%d/smp_affinity" % n, "f")
            put("/sys/bus/cpu/devices/cpu3/online", "1")
            for dev, queues in ("eth0", 4), ("wan", 1), ("wlan1", 1):
                for q in range(queues):
                    put("/sys/class/net/%s/queues/rx-%d/rps_cpus" % (dev, q), "1")
            put("/sys/class/net/wlan1/phy80211/index", "1")
            put("/sys/class/net/eth0/threaded", "0")
            put("/proc/sys/net/core/netdev_max_backlog", "4000")
            script = os.path.join(HERE, "../mr8300/files/usr/lib/gateway/cores.sh")
            # the programs of the ethernet, in the order in which the driver starts them; 990 and 1001: not by the letters
            eth = dict(zip((990, 991, 1000, 1001, 1002, 1003, 1004, 1005), ("eth0-12", "eth0-0", "eth0-11", "eth0-0", "eth0-10", "eth0-0", "eth0-9", "eth0-0")))
            for pid, name in {**eth, 77: "eth01-3", 78: "phy0-8"}.items():
                put("/proc/%d/comm" % pid, "napi/" + name)
            put("/proc/79/comm", "procd")
            put("/bin/taskset", '#!/bin/sh\necho "$*" >> "$CORES_ROOT/pinned"; echo "a mask"')
            os.chmod(d + "/bin/taskset", 0o755)
            env = dict(os.environ, CORES_ROOT=d, PATH=d + "/bin:" + os.environ["PATH"])
            read = lambda name: open(d + name).read().strip()
            # another interface than Wi-Fi is no reason to do anything
            subprocess.run(["sh", script, "net"], env=dict(env, HOTPLUG_TYPE="net", ACTION="add", INTERFACE="wan"), check=True)
            self.assertEqual(read("/proc/irq/31/smp_affinity"), "f")
            for how, more in (["setup"], {}), (["1"], {}), (["net"], dict(HOTPLUG_TYPE="net", ACTION="add", INTERFACE="wlan1")):
                put("/proc/irq/31/smp_affinity", "f")
                r = subprocess.run(["sh", script] + how, env=dict(env, **more), capture_output=True, text=True)
                self.assertEqual((r.returncode, r.stdout + r.stderr), (0, ""))
                self.assertEqual({n: read("/proc/irq/%d/smp_affinity" % n) for n in irqs},
                                 {30: "2", 31: "2", 32: "8", 33: "8", 34: "2", 35: "2", 36: "8", 37: "8", 50: "1", 51: "4", 60: "f", 61: "f"})
                self.assertEqual([read("/sys/class/net/eth0/queues/rx-%d/rps_cpus" % q) for q in range(4)], ["8", "2", "8", "2"])
                self.assertEqual((read("/sys/class/net/wlan1/queues/rx-0/rps_cpus"), read("/sys/class/net/wan/queues/rx-0/rps_cpus")), ("a", "1"))
                # what version 1.0.22 changed is put back, for an update does not restart the router
                self.assertEqual((read("/sys/class/net/eth0/threaded"), read("/proc/sys/net/core/netdev_max_backlog")), ("1", "1000"))
                # each on the core of its interrupt: queue 3 taken in, 3 sent, 2, 2, 1, 1, 0, 0
                self.assertEqual(sorted(read("/pinned").split("\n"), key=lambda l: int(l.split()[2])),
                                 ["-p %d %d" % x for x in zip((8, 8, 2, 2, 8, 8, 2, 2), eth)])
                os.remove(d + "/pinned")
            for link in "/usr/libexec/platform/packet-steering.sh", "/etc/hotplug.d/net/30-cores":
                self.assertEqual(os.readlink(d + link), "/usr/lib/gateway/cores.sh")
        self.assertIn("cores.sh setup", open(os.path.join(HERE, "../mr8300/files/etc/init.d/gateway")).read())

    @unittest.skipUnless(os.path.exists("/usr/sbin/dnsmasq"), "no dnsmasq")
    def test_dnsmasq_refuses_one_line(self):
        """One wrong record may not take DHCP and DNS away from everybody."""
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(d + "/tmp")
            box, p = apply.System(d), apply.ETC + "dnsmasq.conf"
            good = "interface=lo\ndhcp-range=10.0.1.5,10.0.1.9,1h\ndhcp-host=02:00:00:00:00:01,10.0.1.6\n"
            files = {p: good}
            self.assertEqual((box.check_dns(files), files[p]), ([], good))
            files = {p: good + "dhcp-host=02:00:00:00:00:02,10.0.1.6\ndhcp-option=42,time.example.org\nhost-record=a.lan,10.0.1.7\n"}
            notes = box.check_dns(files)
            self.assertEqual(files[p], good + "host-record=a.lan,10.0.1.7\n")
            self.assertEqual(len(notes), 2)
            self.assertIn("02:00:00:00:00:02", notes[0])
            for bad in "dhcp-range=nonsense\n", "cname=a.lan,b.lan\ncname=b.lan,a.lan\n":
                self.assertRaises(ValueError, box.check_dns, {p: good + bad})
            self.assertEqual((box.check_dns({}), os.listdir(d + "/tmp")), ([], []))

    def test_ports_of_a_forward(self):
        def rule(port, to, ip="10.0.1.60", kind="v4only"):
            f = nft.Firewall({"firewall/nat": [{"id": 1, "chain": "PREROUTING", "target": "DNAT", "protocol": "tcp", "ipVersion": kind, "destination": {"port": port},
                                                "translation": {"address": ip, "port": to}}]}, lambda x: x, [])
            return " ".join(f.nat_rules("PREROUTING")).split(" comment")[0].split(" dnat ")[-1], len(f.notes)
        self.assertEqual(rule("8080", "80"), ("ip to 10.0.1.60:80", 0))
        for same in "80,443", "80", "8000-8010", "8000:8010":
            self.assertEqual(rule(same, same), ("ip to 10.0.1.60", 0))
        self.assertEqual(rule("80,443", "81,444"), ("", 1))
        self.assertEqual(rule("8080", "80", kind="both"), ("ip to 10.0.1.60:80", 0))
        self.assertEqual(rule("8080", "80", "fd00::6", "both"), ("ip6 to [fd00::6]:80", 0))

    def test_who_left_stays_away(self):
        s, now, state = stats.Stats(), [1000.0], ["REACHABLE"]
        old = stats.jout, stats.time.time
        stats.jout = lambda *a: [{"dst": "10.0.1.7", "dev": "br-lan", "lladdr": "02:00:00:00:00:07", "state": state}] if a[0] == "ip" else {}
        stats.time.time = lambda: now[0]
        try:
            there = lambda: s.hosts([("br-lan", None, 1)], [])
            self.assertEqual(len(there()), 1)
            state[0] = "STALE"
            for at, n in (1500, 1), (1700, 0), (1710, 0), (9000, 0):
                now[0] = at
                self.assertEqual(len(there()), n, at)
            state[0] = "REACHABLE"
            self.assertEqual([x["uptime"] for x in there()], [0])
            stats.jout = lambda *a: [{"dst": "10.0.1.8", "dev": "br-lan", "lladdr": "02:00:00:00:00:08", "state": state}] if a[0] == "ip" else {}
            there()
            self.assertEqual(list(s.seen), ["02:00:00:00:00:08"])
        finally:
            stats.jout, stats.time.time = old

    def test_vpn_password_is_text(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(HERE, "../mr8300/files/usr/lib/gateway/vpn-login.sh")) as f:
                text = f.read()
            self.assertIn("/etc/gateway/vpn-users", text)
            for name, t in ("login", text.replace("/etc/gateway/vpn-users", d + "/users")), ("users", "7\t0000\nann\tpa ss\n"):
                with open(os.path.join(d, name), "w") as f:
                    f.write(t)
            for user, word, ok in ("7", "0000", True), ("7", "0", False), ("7", "0e5", False), ("07", "0000", False), ("ann", "pa ss", True), ("ann", "pa", False):
                with open(d + "/given", "w") as f:
                    f.write(user + "\n" + word + "\n")
                self.assertEqual(subprocess.run(["sh", d + "/login", d + "/given"]).returncode == 0, ok, (user, word))

    def test_the_ways_of_cores_sh(self):
        """What ways.py tries: every way, for both radios, and from any way to any other."""
        names = ["ethernet:txq0", "ethernet:rxq0", "ethernet:txq4", "ethernet:rxq2", "ethernet:txq8", "ethernet:rxq4", "ethernet:txq12", "ethernet:rxq6"]
        script = os.path.join(HERE, "../mr8300/files/usr/lib/gateway/cores.sh")
        for radio, two, three in ("soc/40000000.pci/pci0000:00", "6", ["2", "4", "8"]), ("soc/a800000.wifi", "3", ["1", "2", "8"]):
            with tempfile.TemporaryDirectory() as d:
                def put(name, text):
                    os.makedirs(os.path.dirname(d + name), exist_ok=True)
                    open(d + name, "w").write(text + "\n")
                put("/proc/interrupts", "\n".join("%3d:  0  0  0  0  GIC-0 %d Level  c080000.%s" % (30 + i, i, n) for i, n in enumerate(names)))
                for i in range(8):
                    put("/proc/irq/%d/smp_affinity" % (30 + i), "f")
                put("/sys/bus/cpu/devices/cpu3/online", "1")
                for q in range(4):
                    put("/sys/class/net/eth0/queues/rx-%d/rps_cpus" % q, "0")
                os.makedirs(d + "/sys/devices/" + radio + "/ieee80211/phy1")
                put("/sys/class/net/phy1-ap4.sta1/queues/rx-0/rps_cpus", "0")
                os.symlink(d + "/sys/devices/" + radio + "/ieee80211/phy1", d + "/sys/class/net/phy1-ap4.sta1/phy80211")
                put("/sys/class/net/eth0/threaded", "1")
                put("/proc/sys/net/core/netdev_max_backlog", "1000")
                os.makedirs(d + "/etc/gateway")
                os.makedirs(d + "/tmp")
                # the threads of the ethernet: for what was sent (queue 3 first), and what takes in
                eth = dict(zip((990, 991, 1000, 1001, 1002, 1003, 1004, 1005), ("eth0-12", "eth0-0", "eth0-11", "eth0-0", "eth0-10", "eth0-0", "eth0-9", "eth0-0")))
                for pid, name in eth.items():
                    put("/proc/%d/comm" % pid, "napi/" + name)
                put("/proc/200/comm", "uow")
                put("/proc/200/cmdline", "/usr/bin/uow\0-twostep\0")
                os.makedirs(d + "/proc/200/task/200")
                os.makedirs(d + "/proc/200/task/201")
                put("/bin/taskset", '#!/bin/sh\necho "$2 $3" >> "$CORES_ROOT/pinned"')
                os.chmod(d + "/bin/taskset", 0o755)
                env = dict(os.environ, CORES_ROOT=d, PATH=d + "/bin:" + os.environ["PATH"])
                read = lambda name: open(d + name).read().strip()

                def run(way, where="/tmp/cores.try"):
                    for f in "/tmp/cores.try", "/etc/gateway/cores", "/pinned":
                        if os.path.exists(d + f):
                            os.remove(d + f)
                    if way:
                        put(where, way)
                    r = subprocess.run(["sh", script], env=env, capture_output=True, text=True)
                    self.assertEqual((r.returncode, r.stdout + r.stderr), (0, ""))
                    return ([read("/proc/irq/%d/smp_affinity" % (30 + i)) for i in range(8)],
                            [read("/sys/class/net/eth0/queues/rx-%d/rps_cpus" % q) for q in range(4)], read("/sys/class/net/phy1-ap4.sta1/queues/rx-0/rps_cpus"),
                            read("/sys/class/net/eth0/threaded"), read("/proc/sys/net/core/netdev_max_backlog"),
                            dict(l.split()[::-1] for l in read("/pinned").split("\n")))
                fresh = run(None)
                uow = lambda m: {"200": m, "201": m}
                napi = lambda masks: {str(p): m for p, m in zip(eth, masks)}
                self.assertEqual(fresh, (["2", "2", "8", "8", "2", "2", "8", "8"], ["8", "2", "8", "2"], "a", "1", "1000",
                                         dict(uow("f"), **napi(["8", "8", "2", "2", "8", "8", "2", "2"]))))
                tx = ["2", two == "6" and "4" or "1"]
                a, b, c = three
                want = {"now": fresh, "other": fresh,
                        "apart": ([tx[0], "8", tx[1], "8", tx[0], "8", tx[1], "8"], [two] * 4, two, "0", "4000", uow(two)),
                        "flows": ([tx[0], "8", tx[1], "8", tx[0], "8", tx[1], "8"], tx * 2, two, "0", "4000", uow(two)),
                        # interrupts: txq and rxq of ring 0, 1, 2, 3; threads: what takes in 3, sent 3, 2, 2, 1, 1, 0, 0
                        "stay": ([a, a, b, b, c, c, a, a], ["0"] * 4, "a", "1", "1000", dict(uow("f"), **napi([a, a, c, c, b, b, a, a]))),
                        "one": (["2", "8", "2", "8", "2", "8", "2", "8"], ["2"] * 4, "2", "0", "4000", uow(two == "6" and "4" or "1")),
                        "soft": (fresh[0], fresh[1], "a", "0", "1000", uow("f"))}
                for x in want:
                    for y in want:
                        self.assertEqual(run(x), want[x], x)
                        self.assertEqual(run(y), want[y], x + " -> " + y)
                # the mesh went to the other radio, and its old interface goes only now
                run("apart")
                put("/sys/class/net/eth0/queues/rx-0/rps_cpus", "f")
                for action, dev, does in ("remove", "wlan0", False), ("remove", "phy1-ap4.sta1.20", False), ("add", "eth9", False), ("remove", "phy1-ap4.sta2", True):
                    subprocess.run(["sh", script, "net"], env=dict(env, HOTPLUG_TYPE="net", ACTION=action, INTERFACE=dev), check=True)
                    self.assertEqual(read("/sys/class/net/eth0/queues/rx-0/rps_cpus"), two if does else "f", (action, dev))
                # what is kept counts without a trial, and a trial goes before it
                self.assertEqual(run("soft", "/etc/gateway/cores"), want["soft"])
                put("/tmp/cores.try", "stay")
                subprocess.run(["sh", script], env=env, check=True)
                self.assertEqual(read("/sys/class/net/eth0/queues/rx-0/rps_cpus"), "0")

    def test_ways_decides_counts_and_puts_back(self):
        sys.path.insert(0, os.path.join(HERE, "../mr8300/files/usr/lib/gateway"))
        import ways
        now, apart, stay = ("now", False), ("apart", False), ("stay", False)
        r = lambda *v: [{"mbps": x} for x in v]
        for res, best, won in (({now: r(200, 200), apart: r(230, 220)}, apart, apart), ({now: r(200, 200), apart: r(230, 200)}, apart, now),
                               ({now: r(200, 200), apart: r(300)}, apart, now), ({now: r(200, 200, 200, 200)}, now, now)):
            self.assertEqual(ways.decide(res, now, best), won)
        clock = [0.0, 0]

        def traffic(mbps):
            """mbps: of each next half second; then nothing"""
            it = iter(mbps)

            def nap(s):
                clock[0] += s
                clock[1] += int(next(it, 0) * s * 125000)
            return nap

        class Clock:
            monotonic = staticmethod(lambda: clock[0])
        old = ways.nap, ways.sent, ways.time, ways.counters, ways.handed
        ways.sent, ways.time = lambda: clock[1], Clock
        come = [1]      # how much of it came in from outside
        ways.counters = lambda: {"sent": clock[1], "wan": 0, "in": clock[1] * come[0], "lost": 0, "soft": 0, "cpu": [], "time": clock[0]}
        try:
            ways.nap = traffic([0] * 4 + [200] * 20)
            self.assertAlmostEqual(ways.measure(False)["mbps"], 200)
            ways.nap = traffic([200] * 10)      # too short
            self.assertIn("too short", ways.measure(False))
            ways.nap = traffic([200] * 8)       # so short that most of it saw nothing
            self.assertIn("too short", ways.measure(False))
            come[0], ways.nap = 0.1, traffic([200] * 20)       # the test to the router itself
            self.assertIn("internet", ways.measure(False))
            come[0] = 1
            for part, took in (0.9, True), (0.1, False):
                got, at = [0], clock[1]
                ways.handed = lambda: int((clock[1] - at) * part)
                ways.nap = traffic([200] * 20)
                self.assertEqual(isinstance(ways.measure(True), dict), took)
            ways.nap = traffic([])
            self.assertRaises(ways.Stop, ways.measure, False)
        finally:
            ways.nap, ways.sent, ways.time, ways.counters, ways.handed = old
        # from the first test to the last, with made-up numbers: what is tried, and what is kept
        for kept, fast, count, keeps, steps in (("apart", {"flows": 400}, 5, "flows\n", True), ("apart", {}, 5, "apart\n", True), ("", {"apart": 300}, 6, "apart\n", True),
                                                ("one", {}, 6, "one\n", True), ("flows", {"now": 900}, 5, "flows\n", True), ("apart", {"off": 500}, 5, "flows\n", False)):
            with tempfile.TemporaryDirectory() as d:
                os.makedirs(d + "/etc/gateway")
                os.makedirs(d + "/tmp")
                open(d + "/etc/gateway/twostep", "w").close()
                if kept:
                    open(d + "/etc/gateway/cores", "w").write(kept + "\n")
                open(d + "/cores.sh", "w").write("exit 0\n")
                code = ("import sys, ways\nways.links = lambda: [1]\n"
                        "ways.read = lambda n, r=ways.read: 'cpu0\\ncpu1\\ncpu2\\ncpu3\\n' if n == '/proc/stat' else r(n)\n"
                        "ways.nap, ways.radio = lambda s: None, lambda: 0\n"
                        "def measure(check):\n    w = ways.read(ways.TRY).strip(); fast = %r\n"
                        "    v = fast.get('off') if not ways.os.path.exists(ways.STEPS) and 'off' in fast else fast.get(w, 200)\n"
                        "    return {'mbps': v, 'wan': v, 'cpu': [1, 2, 3, 4], 'lost': 0, 'soft': 0}\n"
                        "ways.measure = measure\nways.main([])\n") % fast
                r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30, cwd=os.path.join(HERE, "../mr8300/files/usr/lib/gateway"),
                                   env=dict(os.environ, WAYS_ROOT=d, WAYS_CORES=d + "/cores.sh", WAYS_DEAD="2", PYTHONDONTWRITEBYTECODE="1"))
                self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
                self.assertIn("%d tests, about" % count, r.stdout)
                self.assertEqual(r.stdout.count("of %d: start the speed test now." % count), count, r.stdout)
                self.assertIn("Kept: flows" if keeps == "flows\n" and kept != "flows" else "Kept: apart" if not kept else "No way is 10 % faster than", r.stdout)
                self.assertEqual((open(d + "/etc/gateway/cores").read(), os.path.exists(d + "/etc/gateway/twostep"), os.path.exists(d + "/tmp/cores.try")), (keeps, steps, False), r.stdout)
        # an error in the middle: all is as before, also two steps
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(d + "/etc/gateway")
            os.makedirs(d + "/tmp")
            open(d + "/etc/gateway/cores", "w").write("soft\n")
            open(d + "/cores.sh", "w").write('echo run >> "%s/ran"\n' % d)
            env = dict(os.environ, WAYS_ROOT=d, WAYS_CORES=d + "/cores.sh", PYTHONDONTWRITEBYTECODE="1")
            code = ("import sys, ways\nways.links = lambda: [1]\nways.sent = lambda: 0\n"
                    "ways.read = lambda n, r=ways.read: 'cpu0\\ncpu1\\ncpu2\\ncpu3\\n' if n == '/proc/stat' else r(n)\n"
                    "def bad(i, c, of):\n    ways.write(ways.STEPS, ''); ways.write(ways.KEPT, 'x'); ways.write(ways.TRY, 'apart'); raise OSError('broken')\n"
                    "ways.one = bad\nways.main([])\n")
            r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30,
                               cwd=os.path.join(HERE, "../mr8300/files/usr/lib/gateway"))
            self.assertEqual(r.returncode, 1, r.stderr)
            self.assertIn("All is as it was before.", r.stdout)
            self.assertEqual(open(d + "/etc/gateway/cores").read(), "soft\n")
            self.assertEqual([os.path.exists(d + f) for f in ("/etc/gateway/twostep", "/tmp/cores.try", "/etc/gateway/ways.state", "/ran")], [False, False, False, True])

    def test_power_cut_during_ways(self):
        """The memory is empty after it, and the helper gone: the start of the router puts all back."""
        for steps in True, False:
            with tempfile.TemporaryDirectory() as d:
                os.makedirs(d + "/etc/gateway")
                os.makedirs(d + "/tmp")
                open(d + "/cores.sh", "w").write("exit 0\n")
                if steps:
                    open(d + "/etc/gateway/twostep", "w").close()
                env, where = dict(os.environ, WAYS_ROOT=d, WAYS_CORES=d + "/cores.sh", PYTHONDONTWRITEBYTECODE="1"), os.path.join(HERE, "../mr8300/files/usr/lib/gateway")
                code = ("import os, sys, ways\nways.links = lambda: [1]\nways.subprocess.Popen = lambda *a, **k: None\n"
                        "ways.read = lambda n, r=ways.read: 'cpu0\\ncpu1\\ncpu2\\ncpu3\\n' if n == '/proc/stat' else r(n)\n"
                        "def cut(i, c, of):\n    ways.write(ways.STEPS, None if %r else ''); os._exit(9)\n"
                        "ways.one = cut\nways.main([])\n") % steps
                self.assertEqual(subprocess.run([sys.executable, "-c", code], env=env, cwd=where, capture_output=True, timeout=30).returncode, 9)
                shutil.rmtree(d + "/tmp")
                os.mkdir(d + "/tmp")
                self.assertEqual(os.path.exists(d + "/etc/gateway/twostep"), not steps)
                for _ in 1, 2:      # the second time there is nothing to do
                    r = subprocess.run([sys.executable, "ways.py", "recover"], env=env, cwd=where, capture_output=True, text=True, timeout=30)
                    self.assertEqual((r.returncode, r.stderr), (0, ""))
                    self.assertEqual((os.path.exists(d + "/etc/gateway/twostep"), os.path.exists(d + "/etc/gateway/ways.state")), (steps, False))

    def test_page_and_agent_talk(self):
        did = []

        class A:
            class applier:
                extras = {"networks": [{"id": "br0", "dev": "br-lan"}]}

            def status(self):
                return {"stage": "start"}

            def do(self, a):
                if a["do"] == "no":
                    raise takeover.Refused("Not like that")
                did.append(a)
                return {}
        path = os.path.join(tempfile.mkdtemp(), "s")
        srv = web.serve(A(), path)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        class C(http.client.HTTPConnection):
            def connect(self):
                self.sock = socket.socket(socket.AF_UNIX)
                self.sock.connect(path)

        def ask(method, url, body=None):
            c = C("x")
            c.request(method, url, body)
            r = c.getresponse()
            return r.status, json.loads(r.read())
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertEqual(ask("GET", "/state"), (200, {"stage": "start"}))
        self.assertEqual(ask("GET", "/networks"), (200, [{"id": "br0", "dev": "br-lan"}]))
        self.assertEqual(ask("POST", "/do", '{"do": "test", "on": true}'), (200, {}))
        self.assertEqual(did, [{"do": "test", "on": True}])
        self.assertEqual(ask("POST", "/do", '{"do": "no"}'), (422, {"error": "Not like that"}))
        self.assertEqual(ask("POST", "/do", "nonsense")[0], 422)


if __name__ == "__main__":
    unittest.main()
