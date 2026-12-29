#!/bin/sh
# What keeps the one processor core of an EAP245 busy while data goes over the mesh? Waits for a speed test, looks for 6 seconds,
# and prints it. It changes no setting; its files are in the memory, and gone afterwards.
#   wget -qO- https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/eap245/measure/measure.sh | sh
U=${U:-https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/eap245/measure}
SUMS='152f351751c28cdd1ea88e4ee04741156b5deed4f5b1511b19768f71dca62c4d  map.gz
b2c7b11ed98a2055b5ce9a7cf17c41252f1b11ed17364cc1c8dfc3215f7f5856  uowprof.ko'
MIN=${MIN:-100}		# Mbps from which on it counts as a speed test
D=/tmp/uowprof.d
die() { echo "$*"; exit 1; }
[ "$(uname -r)" = 6.12.122 ] || die "This measurement is made for another version of the software: nothing done."
[ ! -d /sys/module/uowprof ] || die "It runs already in another window."
W=$(ls /sys/class/net | grep 'sta0$' | head -n 1); [ -n "$W" ] || die "There is no mesh on this device now."
mkdir -p $D && cd $D || exit 1
trap 'cd /; rmmod uowprof 2>/dev/null; rm -f $D/map.gz $D/map $D/uowprof.ko $D/out; rmdir $D 2>/dev/null' EXIT
trap 'exit 1' INT TERM HUP
echo "Getting the files ..."
for f in map.gz uowprof.ko; do wget -qO $f "$U/$f" || die "Could not get $f: is the internet there?"; done
[ -n "$NOSUM" ] || echo "$SUMS" | sha256sum -c >/dev/null 2>&1 || die "A file did not arrive well. Try again."
gunzip -c map.gz > map && rm -f map.gz || die "No room in the memory."
b() { cat /sys/class/net/$W/statistics/rx_bytes; }
echo "NOW START THE SPEED TEST ON YOUR COMPUTER. This waits for it (3 minutes at most)."
n=0; x=$(b)
while :; do
	sleep 1; y=$(b); m=$(((y - x) / 125000)); x=$y
	[ $m -lt $MIN ] || break
	n=$((n + 1)); [ $n -lt 180 ] || die "No download of more than $MIN Mbps seen."
done
s() {
	awk '{print $1; exit}' /proc/uptime
	awk '/^cpu /{print $2+$3+$4,$7+$8,$5+$6} /^intr|^ctxt|^processes/{print $2}' /proc/stat
	for i in $W eth0; do for f in rx_bytes rx_packets tx_bytes tx_packets; do cat /sys/class/net/$i/statistics/$f; done; done
}
A=$(s | tr '\n' ' ')
insmod ./uowprof.ko seconds=6 || die "The kernel did not take it."
sleep 7; B=$(s | tr '\n' ' ')
cat /proc/uowprof > out; rmmod uowprof
echo; echo "===== copy from here ====="
echo "$A $B" | awk '{ t=$16-$1; c=0; for(i=2;i<=4;i++) c+=$(i+15)-$i; if (t<=0||c<=0) exit
	printf "programs %d%% packets %d%% idle %d%%; per second: irq %d switch %d started %d\n", 100*($17-$2)/c, 100*($18-$3)/c, 100*($19-$4)/c, ($20-$5)/t, ($21-$6)/t, ($22-$7)/t
	printf "air in %d Mbit %d pkt, out %d Mbit %d pkt; cable in %d Mbit %d pkt, out %d Mbit %d pkt\n", ($23-$8)/125000/t, ($24-$9)/t, ($25-$10)/125000/t, ($26-$11)/t, ($27-$12)/125000/t, ($28-$13)/t, ($29-$14)/125000/t, ($30-$15)/t }'
iw dev $W station dump | awk -F'\t+' '/signal:|bitrate|tx packets|retries|failed/{printf "%s %s; ", $2, $3} END{print ""}'
V=$(cat /var/run/wifi-driver 2>/dev/null)
echo "driver ${V:-old}, $(cat /var/run/unifi-bridge 2>/dev/null), $(grep -c . /proc/modules) modules, bridge rules $(nft list ruleset 2>/dev/null | grep -c 'packets'), confirmations $(cat /sys/module/fewer_acks/parameters/seen 2>/dev/null || echo -) left out $(cat /sys/module/fewer_acks/parameters/left_out 2>/dev/null || echo -)"
awk -v new="$V" '
function hex(s,  i, v) { v = 0; for (i = 3; i <= length(s); i++) v = v * 16 + index("0123456789abcdef", substr(s, i, 1)) - 1; return v }
function find(p,  k, l, h, m, a, o) {		# address -> name
	if (p in seen) return seen[p]
	k = "-"; o = p
	for (m = 1; m <= mods; m++) if (p >= ms[m] && p < ms[m] + ml[m]) { k = mn[m]; o = p - ms[m]; break }
	l = first[k]; h = last[k]
	if (!l || o < at[l]) return seen[p] = (k == "-" ? "?" : k)
	while (l < h) { m = int((l + h + 1) / 2); if (at[m] <= o) l = m; else h = m - 1 }
	return seen[p] = (k == "-" ? "" : k ":") fn[l]
}
FILENAME == "/proc/modules" { m = $1; if (m ~ /^ath10k/ && new == "new") m = m "+"; mods++; mn[mods] = m; ml[mods] = $2; ms[mods] = hex($6); have[m] = 1; next }
FILENAME == "map" { if ($1 != "-" && !($1 in have)) next; n++; if (!($1 in first)) first[$1] = n; last[$1] = n; at[n] = $2 + 0; fn[n] = $3; next }
{	t++
	if ($1 < 2) { c[$1 ? "(programs)" : "?"]++; next }
	f = find($1 + 0); c[f]++
	if (f ~ /dma_cache|blast_|mem(cpy|set|move)|csum|_raw_spin|local_bh|_raw_write|_raw_read|kfree|kmem_cache/) { g = find($2 + 0); if (g != f) d[f " <- " g]++ }
}
END {
	if (!t) exit
	print t " looks"
	for (k in c) if (c[k] * 400 >= t) printf "%5.1f %s\n", 100 * c[k] / t, k | "sort -rn"
	close("sort -rn"); print "called by"
	for (k in d) if (d[k] * 250 >= t) printf "%5.1f %s\n", 100 * d[k] / t, k | "sort -rn"
	close("sort -rn")
}' /proc/modules map out
echo "===== to here ====="
