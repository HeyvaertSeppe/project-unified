"""The speed test of the page: how fast the switch itself reaches the internet, against the servers of Cloudflare's own test.
Zeros, thrown away on arrival, so without encryption: that would only measure the processor. Ookla does not allow its program on
network devices."""
from __future__ import print_function

import socket
import threading
import time

import inform

HOST, LINES, DOWN, UP = "speed.cloudflare.com", 4, 25000000, 10000000
MOST = 600000000     # bytes for one direction
IDLE = {"doing": "", "percent": 0, "now": 0, "ping": 0, "down": 0, "up": 0, "used": 0, "time": 0, "error": ""}


class Refused(Exception):
    pass


class Speed(object):
    def __init__(self, host=HOST, warm=2.0, count=8.0):
        self.host, self.warm, self.count, self.lock, self.r, self.halt = host, warm, count, threading.Lock(), dict(IDLE), threading.Event()

    def status(self):
        with self.lock:
            return dict(self.r)

    def put(self, **kw):
        with self.lock:
            self.r.update(kw)

    def start(self):
        with self.lock:
            if self.r["doing"]:
                return
            self.r = dict(IDLE, doing="ping")
            self.halt = threading.Event()
        t = threading.Thread(target=self.run)
        t.daemon = True
        t.start()

    def stop(self):
        self.halt.set()

    def run(self):
        error = ""
        try:
            self.put(ping=self.ping(), doing="down")
            self.put(down=self.measure(self.get, 0), doing="up", percent=50, now=0)
            self.put(up=self.measure(self.send, 50), percent=100)
        except Refused as exc:
            error = "The test server wants a pause after many tests. Try again in some minutes." if str(exc) == "429" else \
                "The test server refused it (answer %s). Try again later." % exc
        except socket.gaierror:
            error = "The name of the test server cannot be found. Does the switch have a name server and internet?"
        except (socket.error, OSError, ValueError, inform.httplib.HTTPException):
            error = "The test server does not answer. Does the switch have internet?"
        self.put(doing="", now=0, time=int(time.time()), error="Stopped." if self.halt.is_set() else error)

    def ask(self, conn, path):
        conn.request("GET", path, headers={"User-Agent": "unifi-agent"})
        a = conn.getresponse()
        if a.status != 200:
            raise Refused(a.status)
        return a

    def conn(self):
        return inform.httplib.HTTPConnection(self.host, timeout=10)

    def ping(self):
        best = 1e9
        for _ in range(5):          # each on a connection of its own: the server may close it after an answer
            c = self.conn()
            try:
                c.connect()
                t = time.time()
                self.ask(c, "/__down?bytes=0").read()
                best = min(best, time.time() - t)
            finally:
                c.close()
        return round(best * 1000, 1)

    def get(self, moved, over):
        size, c = DOWN, self.conn()
        try:
            while not over.is_set():
                try:
                    a = self.ask(c, "/__down?bytes=%d" % size)
                except Refused as exc:
                    if str(exc) != "403" or size <= 1000000:
                        raise
                    size //= 5         # too much for one
                    c.close()
                    continue
                while not over.is_set():
                    got = len(a.read(65536))
                    if not got:
                        break
                    moved(got)
                c.close()
        finally:
            c.close()

    def send(self, moved, over):
        c, zeros = self.conn(), b"\0" * 32768
        try:
            while not over.is_set():
                c.putrequest("POST", "/__up")
                for k, v in (("User-Agent", "unifi-agent"), ("Content-Type", "application/octet-stream"), ("Content-Length", str(UP))):
                    c.putheader(k, v)
                c.endheaders()
                left = UP
                while left and not over.is_set():
                    part = zeros[:left]
                    c.send(part)
                    left -= len(part)
                    moved(len(part))
                if not left:
                    a = c.getresponse()
                    if a.status != 200:
                        raise Refused(a.status)
                    c.close()
        finally:
            c.close()

    def measure(self, work, begin):
        """Some lines at the same time; what they move counts once they have come up to speed. In Mbps."""
        over, total, failed, lock = threading.Event(), [0], [], threading.Lock()

        def moved(n):
            with lock:
                total[0] += n

        def line():
            try:
                work(moved, over)
            except Exception as exc:       # noqa: B902 - the caller gets it
                if not over.is_set():
                    failed.append(exc)
        lines = [threading.Thread(target=line) for _ in range(LINES)]
        for t in lines:
            t.daemon = True
            t.start()
        began = then = time.time()
        first = last = 0
        since = None
        try:
            while True:
                time.sleep(self.count / 20)
                now, all_ = time.time(), total[0]
                with self.lock:
                    self.r.update(now=round((all_ - last) * 8 / 1e6 / (now - then), 2), used=self.r["used"] + all_ - last,
                                  percent=begin + min(50, int(50 * (now - began) / (self.warm + self.count))))
                all_0, then0, last, then = last, then, all_, now
                if self.halt.is_set():
                    raise ValueError("stopped")
                # a server that refuses more: the lines that are left would only give a figure that is too low
                ended = [e for e in failed if isinstance(e, Refused)] or (len(failed) == LINES and failed)
                if ended and (since is None or then0 - since < self.count / 4):
                    raise ended[0]
                if ended:
                    return round((all_0 - first) * 8 / 1e6 / (then0 - since), 2)
                if since is None:
                    if now - began >= self.warm:
                        since, first = now, all_
                elif now - since >= self.count or (all_ >= MOST and now - since > self.count / 4):
                    if all_ == first:
                        raise socket.error("nothing came")
                    return round((all_ - first) * 8 / 1e6 / (now - since), 2)
        finally:
            over.set()
