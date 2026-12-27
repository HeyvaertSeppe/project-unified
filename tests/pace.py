import socket
import threading
import time

try:
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer
    from SocketServer import ThreadingMixIn
except ImportError:
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from socketserver import ThreadingMixIn


class Pace:
    """A test server like Cloudflare's: it gives and takes zeros at a known pace on each connection, and closes it after an answer."""
    def __init__(self, mbps, at="127.0.0.1", port=0):
        pace, self.refuse, box = mbps * 1e6 / 8, 0, self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def move(self, n, part):
                t = time.time()
                for at in range(0, n, 10000):
                    part(min(10000, n - at))
                    time.sleep(max(0, t + (at + 10000) / pace - time.time()))

            def answer(self, code, n):
                self.send_response(code)
                self.send_header("Content-Length", str(n))
                self.end_headers()
                self.close_connection = True

            def do_GET(self):
                n = int(self.path.split("=")[1])
                if n and (box.refuse or n > 20000000):
                    return self.answer(box.refuse or 403, 0)
                self.answer(200, n)
                try:
                    self.move(n, lambda k: self.wfile.write(b"0" * k))
                except (socket.error, OSError):
                    pass

            def do_POST(self):
                try:
                    self.move(int(self.headers.get("Content-Length")), lambda k: self.rfile.read(k))
                    self.answer(200, 0)
                except (socket.error, OSError):
                    pass

        class Srv(ThreadingMixIn, HTTPServer):
            daemon_threads, request_queue_size = True, 32

            def handle_error(self, *a):
                pass
        self.s = Srv((at, port), H)
        self.host = "127.0.0.1:%d" % self.s.server_address[1]
        t = threading.Thread(target=self.s.serve_forever)
        t.daemon = True
        t.start()
