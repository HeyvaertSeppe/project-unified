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
            def dev(name, queues, radio=None):
                for q in range(queues):
                    put("/sys/class/net/%s/queues/rx-%d/rps_cpus" % (name, q), "1")
                if radio:
                    os.makedirs(d + radio, exist_ok=True)
                    os.symlink(d + radio, d + "/sys/class/net/%s/phy80211" % name)
            low, high = "/sys/devices/platform/soc@0/a800000.wifi/ieee80211/phy1", "/sys/devices/platform/soc@0/40000000.pcie/pci0000:00/0000:01:00.0/ieee80211/phy2"
            dev("eth0", 4)
            dev("wan", 1)
            dev("wlan1", 1, low)
            put("/sys/class/net/eth0/threaded", "1")
            put("/proc/sys/net/core/netdev_max_backlog", "1000")
            script = os.path.join(HERE, "../mr8300/files/usr/lib/gateway/cores.sh")
            env = dict(os.environ, CORES_ROOT=d)
            read = lambda name: open(d + name).read().strip()
            # another interface than Wi-Fi is no reason to do anything
            subprocess.run(["sh", script, "net"], env=dict(env, HOTPLUG_TYPE="net", ACTION="add", INTERFACE="wan"), check=True)
            self.assertEqual(read("/proc/irq/31/smp_affinity"), "f")
            for how, more in (["setup"], {}), (["1"], {}), (["net"], dict(HOTPLUG_TYPE="net", ACTION="add", INTERFACE="wlan1")):
                put("/proc/irq/31/smp_affinity", "f")
                r = subprocess.run(["sh", script] + how, env=dict(env, **more), capture_output=True, text=True)
                self.assertEqual((r.returncode, r.stdout + r.stderr), (0, ""))
                self.assertEqual({n: read("/proc/irq/%d/smp_affinity" % n) for n in irqs},
                                 {30: "2", 31: "8", 32: "1", 33: "8", 34: "2", 35: "8", 36: "1", 37: "8", 50: "1", 51: "4", 60: "f", 61: "f"})
                self.assertEqual([read("/sys/class/net/eth0/queues/rx-%d/rps_cpus" % q) for q in range(4)], ["7"] * 4)
                self.assertEqual((read("/sys/class/net/wlan1/queues/rx-0/rps_cpus"), read("/sys/class/net/wan/queues/rx-0/rps_cpus")), ("7", "1"))
                # out of the ethernet's memory at once, not by a program that waits for its turn
                self.assertEqual((read("/sys/class/net/eth0/threaded"), read("/proc/sys/net/core/netdev_max_backlog")), ("0", "4000"))
            # an access point on the mesh: the core of its radio does not route
            for name, radio, way, second in ("phy1-ap4.sta1", low, "3", "1"), ("phy2-ap1.sta1", high, "2", "2"):
                dev(name, 1, radio)
                subprocess.run(["sh", script], env=dict(env, HOTPLUG_TYPE="net", ACTION="add", INTERFACE=name), check=True)
                self.assertEqual({read("/sys/class/net/%s/queues/rx-0/rps_cpus" % i) for i in ("eth0", "wlan1", name)}, {way})
                self.assertEqual([read("/proc/irq/%d/smp_affinity" % n) for n in (30, 32, 34, 36, 31, 37)], ["2", second, "2", second, "8", "8"])
            shutil.rmtree(d + "/sys/class/net/phy1-ap4.sta1")
            subprocess.run(["sh", script, "1"], env=env, check=True)
            self.assertEqual((read("/sys/class/net/eth0/queues/rx-3/rps_cpus"), read("/proc/irq/36/smp_affinity")), ("6", "4"))
            for link in "/usr/libexec/platform/packet-steering.sh", "/etc/hotplug.d/net/30-cores":
                self.assertEqual(os.readlink(d + link), "/usr/lib/gateway/cores.sh")
        self.assertIn("cores.sh setup", open(os.path.join(HERE, "../mr8300/files/etc/init.d/gateway")).read())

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
