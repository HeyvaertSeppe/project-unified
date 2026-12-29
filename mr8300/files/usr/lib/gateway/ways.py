# SPDX-License-Identifier: GPL-2.0-or-later
"""Which way of dividing the work over the four cores is the fastest here? The router finds out itself and keeps it.

  python3 /usr/lib/gateway/ways.py          5 or 6 tests: press "Start" of the speed test on the page of the access point each time
  python3 /usr/lib/gateway/ways.py back     the normal way again (cores.sh; two steps stays as it is)

It only changes what cores.sh sets and two steps, never the network, and puts all back when it does not end well.
"""
import array, fcntl, glob, json, os, re, signal, socket, struct, subprocess, sys, time

ROOT = os.environ.get('WAYS_ROOT', '')
CORES = os.environ.get('WAYS_CORES', '/usr/lib/gateway/cores.sh')
DEAD = float(os.environ.get('WAYS_DEAD', 360))     # seconds without a sign of life: the helper puts all back
KEPT, STEPS = ROOT + '/etc/gateway/cores', ROOT + '/etc/gateway/twostep'
TRY, ALIVE, LOCK, COUNT = (ROOT + '/tmp/' + n for n in ('cores.try', 'ways.alive', 'ways.lock', 'twostep.json'))
STATE = ROOT + '/etc/gateway/ways.state'     # not in the memory: after a power cut the router puts all back at its start ("recover")
WAYS = ('now', 'apart', 'flows', 'one', 'stay', 'soft')     # of cores.sh
BUSY, QUIET, WAIT, BETTER = 80, 20, 300, 1.10
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)
beats = 0


class Stop(Exception):
    pass


def say(text=''):
    try:
        print(text, flush=True)
    except OSError:     # the SSH connection is gone
        pass


def read(name):
    try:
        with open(name, errors='replace') as f:
            return f.read()
    except OSError:
        return None


def write(name, text):
    """whole or not at all; None takes the file away"""
    if text is None:
        if os.path.exists(name):
            os.remove(name)
        return
    with open(name + '.new', 'w') as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(name + '.new', name)


def nap(seconds):
    global beats
    beats += 1
    with open(ALIVE, 'w') as f:
        f.write('%d %d' % (os.getpid(), beats))
    time.sleep(seconds)


def cores_sh():
    subprocess.run(['sh', CORES], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=True, start_new_session=True)


def links():
    return [p for p in glob.glob('/sys/class/net/*.sta*') if re.search(r'\.sta\d+$', p)]


def number(name):
    return int(read(name) or 0)


def sent():
    return sum(number(p + '/statistics/tx_bytes') for p in links())


def lost():
    """what the driver of eth0 and the switch port before it count as lost, as "ethtool -S" shows it"""
    n = sum(number('/sys/class/net/eth0/statistics/' + f) for f in ('rx_dropped', 'rx_missed_errors', 'rx_fifo_errors', 'rx_over_errors'))
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def ask(raw):
        b = array.array('B', raw)
        fcntl.ioctl(s, 0x8946, struct.pack('16sP', b'eth0', b.buffer_info()[0]) + bytes(24))
        return b.tobytes()
    try:
        k = struct.unpack_from('I', ask(struct.pack('IIQI', 0x37, 0, 2, 0)), 16)[0]
        names = ask(struct.pack('III', 0x1b, 1, k) + bytes(32 * k))
        values = struct.unpack_from('%dQ' % k, ask(struct.pack('II', 0x1d, k) + bytes(8 * k)), 8)
        n += sum(v for i, v in enumerate(values) if re.search(rb'(?i)drop|over|miss|discard', names[12 + 32 * i:44 + 32 * i]))
    except (OSError, struct.error):
        pass
    finally:
        s.close()
    return n


def radio():
    """the core of the radio that carries the mesh, as cores.sh sees it"""
    return 2 if any('/a800000.wifi/' in os.path.realpath(p + '/phy80211') for p in links()) else 0


def counters():
    cpu = [[int(x) for x in l.split()[1:9]] for l in (read('/proc/stat') or '').split('\n') if re.match(r'cpu\d', l)]
    return {'sent': sent(), 'wan': number('/sys/class/net/wan/statistics/rx_bytes'), 'in': number('/sys/class/net/eth0/statistics/rx_bytes'), 'lost': lost(),
            'soft': sum(int(l.split()[1], 16) for l in (read('/proc/net/softnet_stat') or '').split('\n') if l),
            'cpu': [(sum(v), sum(v) - v[3] - v[4]) for v in cpu], 'time': time.monotonic()}


def handed():
    try:
        return json.loads(read(COUNT))['bytes']
    except (TypeError, ValueError, KeyError):
        return 0


def rate():
    """Mbps on the mesh over the next half second"""
    a, t = sent(), time.monotonic()
    nap(0.5)
    return (sent() - a) * 8e-6 / max(time.monotonic() - t, 0.001)


def until_quiet():
    end, quiet = time.monotonic() + 15, 0
    while quiet < 4 and time.monotonic() < end:
        quiet = quiet + 1 if rate() < QUIET else 0


def measure(check):
    """one speed test: its numbers, or what to do when it does not count. check: two steps was just turned on"""
    end, over = time.monotonic() + WAIT, 0
    while over < 2:
        if time.monotonic() > end:
            raise Stop('No speed test started for 5 minutes.')
        if not over:
            start, count = sent(), handed()
        over = over + 1 if rate() > BUSY else 0
    say('   measuring ...')
    for _ in range(3):
        rate()
    a, rates = counters(), []
    for _ in range(10):
        rates.append(rate())
    b = counters()
    steady = min(rates) >= max(sorted(rates)[len(rates) // 2] / 4, QUIET)     # over early: the median is 0 too
    until_quiet()
    if not steady:
        return 'That was too short, start it again.'
    if max(b[k] - a[k] for k in ('wan', 'in')) < (b['sent'] - a['sent']) / 2:     # the router sent it by itself
        return 'That did not come from the internet. Start the test to the internet.'
    if check:
        total = sent() - start
        for _ in range(7):      # the program writes its count every 3 seconds
            nap(0.5)
        if handed() - count < total / 2:
            return 'Start it once more.'      # the first time to a server goes straight
    t = b['time'] - a['time']
    return {'mbps': (b['sent'] - a['sent']) * 8e-6 / t, 'wan': (b['wan'] - a['wan']) * 8e-6 / t,
            'cpu': [100 * (q[1] - p[1]) / max(1, q[0] - p[0]) for p, q in zip(a['cpu'], b['cpu'])],
            'lost': b['lost'] - a['lost'], 'soft': b['soft'] - a['soft']}


def name(c):
    return '%-5s two steps %s' % (c[0], 'on' if c[1] else 'off')


def one(i, c, of):
    """one of the tests; None when it cannot be counted"""
    way, steps = c
    check = steps and not os.path.exists(STEPS)
    write(STEPS, (read(STEPS) or '') if steps else None)
    write(TRY, way + '\n')
    cores_sh()
    for _ in range(8):
        nap(0.5)
    text = '%d of %d: start the speed test now.' % (i, of)
    for _ in range(3):
        say(text)
        r = measure(check)
        if isinstance(r, dict):
            line = '%d. %s: mesh %3.0f Mbps, wan %3.0f, cores %s %% (mesh radio: core %d), lost %d, dropped %d' % (
                i, name(c), r['mbps'], r['wan'], ' '.join('%.0f' % x for x in r['cpu']), radio(), r['lost'], r['soft'])
            say(line)
            return dict(r, line=line)
        text = '%d of %d: %s' % (i, of, r)
    say('%d. %s: could not be measured.' % (i, name(c)))
    return None


def average(results, c):
    v = [r['mbps'] for r in results.get(c, [])]
    return sum(v) / len(v) if v else 0


def decide(results, now, best):
    """the second round measured "now" (the way at the start) and the best again: it wins with 10 % more on average"""
    return best if best != now and len(results[best]) > 1 and average(results, best) >= BETTER * average(results, now) else now


def plan(now):
    """what to try after the way of now"""
    return [c for c in (('apart', now[1]), ('flows', now[1]), ('flows', not now[1])) if c != now]


def tests(now):
    """all tests; returns the winner, "now" when nothing is clearly better, and the lines for the table"""
    results, lines, others = {}, [], plan(now)

    def run(c):
        r = one(len(lines) + 1, c, len(others) + 3)
        if r:
            results.setdefault(c, []).append(r)
        elif c == now:
            raise Stop('The way of now could not be measured, so nothing can be compared.')
        lines.append(r['line'] if r else '%d. %s: could not be measured.' % (len(lines) + 1, name(c)))

    def fastest():
        return max(results, key=lambda c: average(results, c))

    for c in [now] + others:
        run(c)
    best = fastest()
    run(now)
    run(best)
    lines += ['average %s: %3.0f Mbps' % (name(c), average(results, c)) for c in results]
    return decide(results, now, best), lines


def restore(was):
    """all as at the start"""
    for what, path in (('cores', KEPT), ('steps', STEPS)):
        if read(path) != was[what]:
            write(path, was[what])
    write(TRY, None)
    cores_sh()
    write(STATE, None)


def guard(token):
    """the helper, a program of its own: puts all back when the tool is gone"""
    seen, since = None, time.monotonic()
    while True:
        time.sleep(min(5, DEAD / 4))
        try:
            was = json.loads(read(STATE))
        except (TypeError, ValueError):
            return
        if was['token'] != token:
            return
        x = read(ALIVE)
        if x != seen:
            seen, since = x, time.monotonic()
        elif time.monotonic() - since > DEAD:
            return restore(was)


def stopped(signum, frame):
    for s in SIGNALS:
        signal.signal(s, signal.SIG_IGN)    # putting back is not to be stopped
    raise Stop('Stopped.')


def main(args):
    if args[:1] == ['guard']:
        return guard(args[1])
    if args not in ([], ['back'], ['recover']):
        sys.exit('use: python3 ways.py [back]')
    if not os.path.exists(CORES):
        sys.exit('This router has no cores.sh: update it first. Nothing was changed.')
    lock = open(LOCK, 'a')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit('ways.py runs already. Nothing was changed.')
    left = read(STATE)
    if left:    # a run that was killed, and its helper did not get to it yet
        restore(json.loads(left))
        say('An earlier run did not end: all is put back first.')
    if args == ['recover']:
        return
    if args:
        write(KEPT, None)
        write(TRY, None)
        cores_sh()
        say('The normal way again.')
        return
    if not links():
        sys.exit('No access point is on the mesh of this router now. Nothing was changed.')
    if len(re.findall(r'(?m)^cpu\d', read('/proc/stat') or '')) != 4:
        sys.exit('This does not have 4 cores. Nothing was changed.')
    was = {'token': '%d.%f' % (os.getpid(), time.time()), 'cores': read(KEPT), 'steps': read(STEPS)}
    steps = was['steps'] is not None
    kept = (was['cores'] or '').strip()
    now = (kept if kept in WAYS else 'now', steps)
    for s in SIGNALS:
        signal.signal(s, stopped)
    done = False
    try:
        write(STATE, json.dumps(was))
        nap(0)
        subprocess.Popen([sys.executable, os.path.abspath(__file__), 'guard', was['token']], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, cwd='/')
        say('%d tests, about 4 minutes. Each time this says so, press "Start" of the speed test on the page of the access point.' % (len(plan(now)) + 3))
        winner, lines = tests(now)
        for s in SIGNALS:
            signal.signal(s, signal.SIG_IGN)
        if winner == now:
            restore(was)
            end = 'No way is 10 %% faster than %s: all stays as it was.' % ' '.join(name(now).split())
        else:
            write(KEPT, None if winner[0] == 'now' else winner[0] + '\n')
            write(STEPS, (was['steps'] or '') if winner[1] else None)
            write(TRY, None)
            cores_sh()
            write(STATE, None)
            end = 'Kept: %s.' % ' '.join(name(winner).split())
        done = True
        say('\n'.join(['', '===== copy from here ====='] + lines + [end, '===== to here =====']))
        if winner != now:
            say('To go back: python3 /usr/lib/gateway/ways.py back' + (
                '' if winner[1] == steps else ', and turn two steps %s again in the page of the router.' % ('on' if steps else 'off')))
    except Exception as e:
        for s in SIGNALS:
            signal.signal(s, signal.SIG_IGN)
        say(str(e) if isinstance(e, Stop) else 'Error: %r' % e)
    finally:
        if not done:
            for s in SIGNALS:
                signal.signal(s, signal.SIG_IGN)
            try:
                restore(was)
                say('All is as it was before.')
            except Exception as e:     # the helper tries it again
                say('Putting back did not work (%r). Restart the router, then look at two steps on its page.' % e)
    if not done:
        sys.exit(1)


if __name__ == '__main__':
    main(sys.argv[1:])
