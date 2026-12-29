# SPDX-License-Identifier: GPL-2.0-or-later
"""Where do packets wait or get lost between the internet and the mesh? Runs on the MR8300 while a speed test
runs behind the mesh. It only looks: it changes no setting and leaves nothing behind.

  wget -qO- https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/mr8300/measure/measure.py | python3 - functions

The word "functions" adds which kernel functions keep the four cores busy: a small kernel module is put in for those seconds only.
"""
import array, bisect, fcntl, glob, os, re, signal, socket, struct, subprocess, sys, time

MIN = int(os.environ.get('MIN', 100))   # Mbps from which on it counts as a speed test
SECONDS = int(os.environ.get('SECONDS', 6))


def read(name):
    try:
        with open(name) as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return ''


def run(*a):
    try:
        return subprocess.run(a, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return ''


def counters(dev):
    """what the driver of a port counts, as "ethtool -S" shows it"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def ask(raw):
        b = array.array('B', raw)
        fcntl.ioctl(s, 0x8946, struct.pack('16sP', dev.encode(), b.buffer_info()[0]) + bytes(24))
        return b.tobytes()
    try:
        n = struct.unpack_from('I', ask(struct.pack('IIQI', 0x37, 0, 2, 0)), 16)[0]
        names = ask(struct.pack('III', 0x1b, 1, n) + bytes(32 * n))
        values = struct.unpack_from('%dQ' % n, ask(struct.pack('II', 0x1d, n) + bytes(8 * n)), 8)
        return {names[12 + 32 * i:44 + 32 * i].split(b'\0')[0].decode(): v for i, v in enumerate(values)}
    except (OSError, struct.error):
        return {}
    finally:
        s.close()


def children():
    return [os.path.basename(p) for p in glob.glob('/sys/class/net/*.sta*')]


def sent(dev):
    return int(read('/sys/class/net/%s/statistics/tx_bytes' % dev) or 0)


def station(dev):
    """of the other side of the mesh: its numbers, and what the queue for it did"""
    out, r, queue = '', {}, None
    for _ in range(3):
        out = out or run('iw', 'dev', dev, 'station', 'dump', '-v')
    for line in out.split('\n'):
        k, _, v = line.strip().partition(':')
        if k in ('tx packets', 'tx retries', 'tx failed', 'rx packets', 'rx drop misc', 'tx duration', 'rx duration'):
            r[k] = int(re.sub(r'\D.*', '', v.strip()) or 0)
        elif k in ('signal', 'tx bitrate', 'rx bitrate', 'expected throughput'):
            r[k] = v.strip()
        f = line.split()
        if 'qsz-pkt' in f:
            queue = f
        elif queue and len(f) == len(queue) and f[0].isdigit():
            for name, x in zip(queue[1:], f[1:]):
                r['q ' + name] = r.get('q ' + name, 0) + int(x)
            r['class ' + f[0]] = int(f[-1])
        elif queue and f:
            queue = None
    return r


def survey(dev):
    dev = dev.split('.sta')[0]
    at = re.search(r'\((\d+) MHz\)', run('iw', 'dev', dev, 'info'))
    use, r = False, {}
    for line in run('iw', 'dev', dev, 'survey', 'dump').split('\n'):
        k, _, v = line.strip().partition(':')
        if k == 'frequency':
            use = 'in use' in v or bool(at) and v.split()[0] == at.group(1)
        elif use and k.startswith('channel ') and v.strip().endswith(' ms'):
            r[k[8:-5]] = int(v.split()[0])
        elif use and k == 'noise':
            r['noise'] = v.strip()
    return r


def cores():
    r = []
    for line in read('/proc/stat').split('\n'):
        f = line.split()
        if len(f) > 8 and re.match(r'cpu\d', f[0]):
            v = [int(x) for x in f[1:9]]
            r.append((sum(v), sum(v) - v[3] - v[4], v[5] + v[6]))
    return r


def soft():
    return [[int(x, 16) for x in line.split()] for line in read('/proc/net/softnet_stat').strip().split('\n')]


def threads():
    """the threads that take the packets of the ethernet: which core they are on, and may be on"""
    r = {}
    if read('/sys/class/net/eth0/threaded').strip() == '0':     # there are none, and looking costs time too
        return r
    for p in glob.glob('/proc/[0-9]*'):
        if read(p + '/comm').startswith('napi/'):
            stat, status = read(p + '/stat').rsplit(')', 1)[-1].split(), read(p + '/status')
            if len(stat) > 36:
                may = re.search(r'Cpus_allowed_list:\s*(\S+)', status)
                wait = (read(p + '/schedstat').split() + ['0'] * 3)[1]
                r[p[6:]] = (read(p + '/comm').strip(), int(stat[36]), may.group(1) if may else '?', int(stat[11]) + int(stat[12]), int(wait))
    return r


PORTS = ('eth0', 'wan', 'lan1', 'lan2', 'lan3', 'lan4')


def look(dev):
    r = {'time': time.monotonic(), 'station': station(dev), 'survey': survey(dev), 'cores': cores(), 'soft': soft(), 'threads': threads()}
    r['ports'] = {p: counters(p) for p in PORTS}
    r['net'] = {}
    for p in PORTS + (dev,):
        for f in ('rx_packets', 'rx_bytes', 'tx_packets', 'tx_bytes', 'rx_dropped', 'tx_dropped', 'rx_errors', 'tx_errors'):
            r['net'][p, f] = int(read('/sys/class/net/%s/statistics/%s' % (p, f)) or 0)
    return r


# The functions part: only with the word "functions", only with kernel 6.12.122 of this router. The files are in this folder.
FUNC_KERNEL, FUNC_MACHINE = '6.12.122', 'armv7l'
FUNC_FOLDER = 'https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/mr8300/measure'
FUNC_SUMS = {'uowprof.ko': '9260e5a58dbf8f142f1a254402daf58e67242368da84675df1f1e557b651cede',
             'map.gz': '3a2e7f8c83d764cd8c22ebf5a89c085351214c505c61d1125c8cb043201f77fd'}
PROC, SYS = os.environ.get('UOW_PROC', '/proc'), os.environ.get('UOW_SYS', '/sys')
VAR, TMP = os.environ.get('UOW_VAR', '/var/run'), os.environ.get('UOW_TMP', '/tmp')
HOT = re.compile(r'dma_cache|blast_|mem(cpy|set|move)|csum|_raw_spin|local_bh|_raw_write|_raw_read|kfree|kmem_cache')


class Functions:
    def __init__(self):
        self.base = os.environ.get('U', FUNC_FOLDER)
        self.dir, self.table, self.mods, self.memo = None, {}, [], {}
        self.ours = self.on = False

    def left_out(self, why):
        print('functions: left out, ' + why, flush=True)

    def fetch(self):
        u = os.uname()
        kernel, machine = os.environ.get('UOW_KERNEL', u.release), os.environ.get('UOW_MACHINE', u.machine)
        if (kernel, machine) != (FUNC_KERNEL, FUNC_MACHINE):
            return self.left_out('this is kernel %s on %s; it is made for %s on %s' % (kernel, machine, FUNC_KERNEL, FUNC_MACHINE))
        try:
            self.dir = '%s/uowprof.%d' % (TMP, os.getpid())
            os.mkdir(self.dir)
        except OSError:
            return self.left_out('there is no room in %s' % TMP)
        for f in ('uowprof.ko', 'map.gz'):
            try:
                got = subprocess.run(['wget', '-qO', self.dir + '/' + f, self.base + '/' + f], timeout=300).returncode == 0
            except (OSError, subprocess.SubprocessError):
                got = False
            if not got:
                return self.left_out('could not get ' + f)
            if (run('sha256sum', self.dir + '/' + f).split() or [''])[0] != FUNC_SUMS[f]:
                return self.left_out(f + ' is not the file it should be')
        try:
            text = subprocess.run(['gunzip', '-c', self.dir + '/map.gz'], stdout=subprocess.PIPE, text=True, timeout=300).stdout
        except (OSError, subprocess.SubprocessError):
            return self.left_out('could not unpack the names')
        for line in text.split('\n'):
            f = line.split()
            if len(f) == 3:
                t = self.table.setdefault(f[0], ([], []))
                t[0].append(int(f[1]))
                t[1].append(f[2])
        new = read(VAR + '/wifi-driver').strip() == 'new'     # our newer driver is called ath10k_core+ in the names
        for line in read(PROC + '/modules').split('\n'):
            f = line.split()
            if len(f) >= 6:
                self.mods.append((f[0] + '+' if new and f[0].startswith('ath10k') else f[0], int(f[5], 16), int(f[1])))

    def load(self, seconds):
        if not self.table:
            return
        if os.path.exists(SYS + '/module/uowprof'):
            return self.left_out('it runs already in another window')
        self.ours = True
        try:
            self.on = subprocess.run(['insmod', self.dir + '/uowprof.ko', 'seconds=%d' % seconds], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, timeout=60).returncode == 0
        except (OSError, subprocess.SubprocessError):
            self.on = False
        if not self.on:
            self.left_out('the kernel did not take uowprof.ko')

    def find(self, p):
        """the function that holds address p, as "module:function" (the module's name as in the map)"""
        if p not in self.memo:
            k, o = '-', p
            for m, base, size in self.mods:
                if base <= p < base + size:
                    k, o = m, p - base
                    break
            t = self.table.get(k)
            if not t or o < t[0][0]:
                self.memo[p] = '?' if k == '-' else k
            else:
                self.memo[p] = (k + ':' if k != '-' else '') + t[1][bisect.bisect_right(t[0], o) - 1]
        return self.memo[p]

    def label(self, at):
        return '(unknown)' if at == 0 else '(in a program)' if at == 1 else self.find(at)

    def report(self):
        if not self.on:
            return
        cores = {}
        for line in read(PROC + '/uowprof').split('\n'):
            f = line.split()
            if len(f) == 4 and all(x.isdigit() for x in f):
                cores.setdefault(int(f[0]), []).append((int(f[1]), int(f[2]), int(f[3])))
        callers, total, comm = {}, 0, {}
        print('\nfunctions: where the cores were (functions with 2 % and more of the looks of a core)')
        for c in sorted(cores):
            looks = cores[c]
            n, count, turn = len(looks), {}, {}
            total += n
            for at, by, pid in looks:
                if at > 1:
                    f = self.find(at)
                    count[f] = count.get(f, 0) + 1
                    if HOT.search(f) and self.label(by) != f:
                        g = f + ' <- ' + self.label(by)
                        callers[g] = callers.get(g, 0) + 1
                if pid:
                    if pid not in comm:
                        comm[pid] = read('%s/%d/comm' % (PROC, pid)).strip() or '?'
                    turn[comm[pid]] = turn.get(comm[pid], 0) + 1
            print('core %d, %d looks: idle %.1f %%, in programs %.1f %%' % (
                c, n, 100.0 * sum(1 for a, b, p in looks if p == 0) / n, 100.0 * sum(1 for a, b, p in looks if a == 1) / n))
            for f, k in [x for x in sorted(count.items(), key=lambda x: -x[1]) if x[1] * 50 >= n][:14]:
                print('  %5.1f %% %s' % (100.0 * k / n, f))
            if turn:
                print('  who had the turn: ' + ', '.join('%.1f %% %s' % (100.0 * k / n, name) for name, k in
                                                       sorted(turn.items(), key=lambda x: -x[1])[:5]))
        print('who called it (functions that lock, copy, sum or clean the cache):')
        for g, k in [x for x in sorted(callers.items(), key=lambda x: -x[1]) if x[1] * 250 >= total][:15]:
            print('  %5.1f %% %s' % (100.0 * k / total, g))

    def close(self):
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN)
        if self.ours and os.path.exists(SYS + '/module/uowprof'):
            try:
                if subprocess.run(['rmmod', 'uowprof'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60).returncode:
                    print('functions: could not remove uowprof; remove it with: rmmod uowprof', flush=True)
            except (OSError, subprocess.SubprocessError):
                print('functions: could not remove uowprof; remove it with: rmmod uowprof', flush=True)
        if self.dir:
            try:
                for f in os.listdir(self.dir):
                    os.remove(self.dir + '/' + f)
                os.rmdir(self.dir)
            except OSError:
                pass


def main(fn=None):
    if not children():
        sys.exit('No access point is on the mesh of this router now.')
    print('NOW START THE SPEED TEST (on the page of the access point, or on a computer behind it). This waits for it, 3 minutes at most.', flush=True)
    before, end, dev = {d: sent(d) for d in children()}, time.monotonic() + 180, ''
    while not dev:
        if time.monotonic() > end:
            sys.exit('No download of more than %d Mbps over the mesh seen.' % MIN)
        t = time.monotonic()
        time.sleep(1)
        now = {d: sent(d) for d in children()}
        for d in now:
            if (now[d] - before.get(d, now[d])) / 125000 / (time.monotonic() - t) > MIN:
                dev = d
        before = now
    time.sleep(1.5)
    a = look(dev)
    if fn:
        fn.load(SECONDS)
    waiting, seen, base = [], {}, time.monotonic()
    while time.monotonic() - base < SECONDS:
        time.sleep(0.4)
        waiting.append(station(dev).get('q qsz-pkt', 0))
        for name, core, may, _, _ in threads().values():
            seen.setdefault(name, []).append(core)
    b = look(dev)
    t = b['time'] - a['time']
    d = lambda p, f: b['net'][p, f] - a['net'][p, f]
    mbit = lambda p, f: d(p, f) / 125000 / t
    print('\n===== copy from here =====')
    print('%.1f s; %s' % (t, read('/etc/ap-version').strip() or '?'))
    for p in PORTS + (dev,):
        if d(p, 'rx_packets') + d(p, 'tx_packets') > 100 * t:
            bad = ' '.join('%s %d' % (f, d(p, f)) for f in ('rx_dropped', 'tx_dropped', 'rx_errors', 'tx_errors') if d(p, f))
            print('%s: in %d Mbit %d pkt/s, out %d Mbit %d pkt/s %s' % ('mesh' if p == dev else p, mbit(p, 'rx_bytes'), d(p, 'rx_packets') / t, mbit(p, 'tx_bytes'), d(p, 'tx_packets') / t, bad))
    s, u = a['station'], b['station']
    g = lambda k: u.get(k, 0) - s.get(k, 0)
    print('to the access point: %d frames, tried again %d, lost %d (%.3f %%); queue: dropped %d, marked %d, too full %d' % (
        g('tx packets'), g('tx retries'), g('tx failed'), 100 * g('tx failed') / max(1, g('tx packets')), g('q drops'), g('q marks'), g('q overlmt')))
    print('waiting in the queue: %s packets; class 0 is normal: %s' % (' '.join(map(str, waiting)), ', '.join('%s: %d' % (k[6:], g(k)) for k in u if k.startswith('class ') and g(k))))
    print('since it came: %d frames, tried again %d, lost %d, dropped %d' % (u.get('tx packets', 0), u.get('tx retries', 0), u.get('tx failed', 0), u.get('q drops', 0)))
    print('signal %s; out %s; in %s' % (re.sub(r'\s+', ' ', u.get('signal', '?')), u.get('tx bitrate', '?'), u.get('rx bitrate', '?')))
    x, y = a['survey'], b['survey']
    print('air: ' + ', '.join('%s %d' % (k, y[k] - x.get(k, 0)) for k in y if k != 'noise') + ' ms; noise ' + str(y.get('noise', '?')))
    c = [(q[1] - p[1], q[2] - p[2], max(1, q[0] - p[0])) for p, q in zip(a['cores'], b['cores'])]
    print('cores: ' + ' '.join('%d%%(%d)' % (100 * k[0] / k[2], 100 * k[1] / k[2]) for k in c) + ', in brackets packets')
    print('taken in, dropped, cut short: ' + ' '.join('%d/%d/%d' % tuple(q[i] - p[i] for i in range(3)) for p, q in zip(a['soft'], b['soft'])))
    for pid, (name, _, may, used, wait) in sorted(b['threads'].items(), key=lambda k: int(k[0])):
        old = a['threads'].get(pid, (0, 0, 0, used, wait))
        if used - old[3] > 1 or wait - old[4] > 1000000:
            on = seen.get(name, [])
            print('%s: %d%% of a core, may be on %s, was on %s, waited %d ms' % (name, (used - old[3]) / t, may, ' '.join('%d:%d' % (k, on.count(k)) for k in sorted(set(on))), (wait - old[4]) / 1e6))
    for p in PORTS:
        v = {k: b['ports'][p][k] - a['ports'][p].get(k, 0) for k in b['ports'][p]}      # what goes into the switch and does not come out is lost there
        odd = {k: n for k, n in v.items() if n and re.search(r'(?i)err|over|under|drop|filt|pause|coll|abort|defer|runt|frag|long|discard|unicast|q\d_pkt', k)}
        if odd:
            print('%s: %s' % (p, ', '.join('%s %d' % i for i in odd.items())))
    flows = read('/proc/net/nf_conntrack').split('\n')
    print('connections %d, on the fast path %d' % (len(flows) - 1, sum('OFFLOAD' in f for f in flows)))
    if fn:
        fn.report()
    print('===== to here =====')


def entry():
    fn = Functions() if 'functions' in sys.argv[1:] else None
    if fn:
        def stop(sig, frame):
            sys.exit('stopped by signal %d' % sig)
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, stop)
    try:
        if fn:
            fn.fetch()
        main(fn)
    finally:
        if fn:
            fn.close()


if __name__ == '__main__':
    entry()

