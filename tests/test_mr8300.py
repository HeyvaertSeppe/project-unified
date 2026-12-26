"""python3 tests/test_mr8300.py      The gateway half of the Linksys MR8300. As root, nft itself also judges the firewall rules."""
import http.client
import http.server
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = os.path.join(HERE, "..", "mr8300", "agent")
sys.path.insert(0, AGENT)
sys.dont_write_bytecode = True
import agent
import apply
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
        a.cycle()
        self.assertEqual((a.pending, a.s["cfgversion"]), (None, "v1"))

    def test_slow_is_not_wrong(self):
        self.assertEqual(apply.run(["sleep", "5"], timeout=0.2), "")
        with self.assertRaises(RuntimeError):
            apply.run(["sleep", "5"], timeout=0.2, check=True)

    def test_firewall_lets_answers_in(self):
        fw = [v for k, v in apply.build(self.sent(1, 2), ports())[0].items() if k.endswith("firewall-safe.nft")][0]
        chain = fw[fw.index("chain input {"):]
        self.assertLess(chain.index("established"), chain.index("jump c_INPUT"))

    def test_page_and_agent_talk(self):
        did = []

        class A:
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
        self.assertEqual(ask("POST", "/do", '{"do": "test", "on": true}'), (200, {}))
        self.assertEqual(did, [{"do": "test", "on": True}])
        self.assertEqual(ask("POST", "/do", '{"do": "no"}'), (422, {"error": "Not like that"}))
        self.assertEqual(ask("POST", "/do", "nonsense")[0], 422)


if __name__ == "__main__":
    unittest.main()
