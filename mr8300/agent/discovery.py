"""Answers programs that look for UniFi devices, such as the WiFiman app: they ask every address on UDP port 10001. Without an answer they go by
the maker of the MAC address, and this box would be a "Belkin". Only devices in the box's own networks get an answer."""
import binascii
import ipaddress
import logging
import socket
import struct
import threading

LOG = logging.getLogger("gateway")
PORT, IP_PKTINFO = 10001, 8
AGAIN = 30      # the access point half has the port while it waits to be adopted


def packet(version, me, ip, seq=1):
    """`me`: mac, model, sysid, firmware, hostname, uptime, adopted. Fields: type (1 byte), length (2 bytes), value. Version 1 and 2 share them."""
    mac, u32 = binascii.unhexlify(me["mac"].replace(":", "")), struct.Struct(">I").pack
    model, name = me["model"].encode(), me["hostname"].encode("utf-8")[:63]
    out = b""
    for t, v in ((0x01, mac), (0x02, mac + ipaddress.ip_address(ip).packed), (0x03, ("%s.v%s" % (me["model"], me["firmware"])).encode()),
                 (0x0A, u32(me["uptime"])), (0x0B, name), (0x0C, model), (0x10, struct.pack("<H", me["sysid"])), (0x12, u32(seq)), (0x13, mac),
                 (0x14, model), (0x15, model), (0x16, me["firmware"].encode()), (0x17, u32(0 if me["adopted"] else 1))):
        out += struct.pack(">BH", t, len(v)) + v
    return struct.pack(">BBH", version, 6 if version == 2 else 0, len(out)) + out


def answer(question, asker, ip, networks, me, seq=1):
    """The packet to send back, or None."""
    if len(question) != 4 or question[0] not in (1, 2) or question[2:] != b"\0\0":
        return None
    if question[1] not in ((0,) if question[0] == 1 else (0, 8)):
        return None
    if not any(ipaddress.ip_address(asker) in n for n in networks):
        return None
    return packet(question[0], me, ip, seq)


def serve(stop, networks, who):
    """`networks()` and `who()` are asked at each question."""
    seq, said = 0, ""
    while not stop.is_set():
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.setsockopt(socket.IPPROTO_IP, IP_PKTINFO, 1)
                s.bind(("", PORT))
                s.settimeout(5)
                while not stop.is_set():
                    try:
                        q, extra, _, peer = s.recvmsg(64, 128)
                    except socket.timeout:
                        continue
                    here = next((d[4:8] for l, t, d in extra if (l, t) == (socket.IPPROTO_IP, IP_PKTINFO)), None)
                    seq += 1
                    a = here and answer(q, peer[0], socket.inet_ntoa(here), networks(), who(), seq)
                    if a:       # from the address that was asked, else the asker does not take it
                        s.sendmsg([a], [(socket.IPPROTO_IP, IP_PKTINFO, struct.pack("@I", 0) + here + b"\0" * 4)], 0, peer)
        except Exception as exc:
            if str(exc) != said:
                said = str(exc)
                LOG.info("programs that look for UniFi devices get no answer yet: %s", exc)
            stop.wait(AGAIN)


def start(*a):
    threading.Thread(target=serve, args=a, daemon=True).start()
