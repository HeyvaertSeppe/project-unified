#!/bin/sh
# Spreads the work of the network over the four cores of this router.
#
# Without this every interrupt arrives at core 0, and OpenWrt's own script (packet-steering.uc) gives the ethernet's further work to core 0
# too. So one core did all of internet -> Wi-Fi: 450 Mbps from the internet and 400 to the mesh were possible, but only 200 through both.
# Now:	core 0	the radio of channel 100 and up (its interrupt goes through PCIe and cannot be moved), and 2.4 GHz
#	core 2	the radio of channel 36 to 64
#	core 1 and 3	the ethernet: one takes a packet in, the other routes it. They change places for each next queue
#
# That is the way "now". "ways.py" tries others on the router itself and keeps the fastest in /etc/gateway/cores:
#	apart	core 3 only takes in, the other work is on the two cores that are not the mesh radio's (as version 1.0.22)
#	flows	as apart, but each queue has one of the two cores. With both for all queues the kernel has to choose by connection, and it
#		cannot read the packets here yet (its flow_dissector stops at ETH_P_XDSA): all look like one connection, so one core gets
#		everything. The chip did divide them over the queues by connection
#	one	as apart, but all that other work on core 1 alone: one core hands packets to Wi-Fi
#	stay	a packet stays on the core that took it in; the four queues are on the three cores that are not the mesh radio's
#	soft	as now, but the ethernet is emptied in its interrupt
#
# "cores.sh setup" makes OpenWrt call this instead of its own script, and after each new Wi-Fi interface. Take the two links away, and
# "/etc/init.d/packet_steering reload" has the former state again.
R=${CORES_ROOT:-}
if [ "$1" = setup ]; then
	mkdir -p "$R/usr/libexec/platform" "$R/etc/hotplug.d/net"
	for l in usr/libexec/platform/packet-steering.sh etc/hotplug.d/net/30-cores; do
		[ -L "$R/$l" ] || ln -sf /usr/lib/gateway/cores.sh "$R/$l"
	done
fi
if [ "$HOTPLUG_TYPE" = net ]; then
	case $ACTION:$INTERFACE in
		add:*) [ -e "$R/sys/class/net/$INTERFACE/phy80211" ] || exit 0 ;;
		remove:*.sta*.*) exit 0 ;;
		remove:*.sta*) ;;	# the mesh went to another radio, and this one was still there when the new one came
		*) exit 0 ;;
	esac
fi
[ -e "$R/sys/bus/cpu/devices/cpu3" ] || exit 0

put() { [ "$(cat "$2" 2>/dev/null)" = "$1" ] || echo "$1" > "$2"; } 2>/dev/null

# the way: a trial of ways.py goes before what is kept
f=$R/etc/gateway/cores
[ -e "$R/tmp/cores.try" ] && f=$R/tmp/cores.try
way=
[ -r "$f" ] && read -r way _ < "$f"
case $way in apart|flows|one|stay|soft) ;; *) way=now ;; esac

# 1 = core 0, 2 = core 1, 4 = core 2, 8 = core 3. The radio of the mesh: PCIe on core 0, the built-in 5 GHz on core 2
two=6 three="2 4 8" tx=4 free=4	# two cores, three without it; tx: besides core 1; free: for "one"
for i in "$R"/sys/class/net/*.sta*/phy80211; do
	case $(readlink -f "$i") in */a800000.wifi/*) two=3 three="1 2 8" tx=1 free=1 ;; esac
done

# number of the interrupt, and the cores for it
awk -v way=$way -v tx=$tx -v three="$three" 'BEGIN { split(three, c, " ") }
$1 ~ /^[0-9]+:$/ {
	irq = $1; sub(":", "", irq); name = $NF; m = 0
	if (name ~ /ethernet:[rt]xq[0-9]+$/) {		# four of each are in use: rxq0, 2, 4, 6 and txq0, 4, 8, 12
		rx = name ~ /:rxq/; q = name; sub(/.*q/, "", q); q = int(q / (rx ? 2 : 4))
		if (way == "stay") m = c[q % 3 + 1]
		else if (way == "apart" || way == "flows") m = rx ? 8 : q % 2 ? tx : 2
		else if (way == "one") m = rx ? 8 : 2
		else m = q % 2 ? 8 : 2
	} else if (name == "ath10k_ahb") {		# 200 is 2.4 GHz, 201 is channel 36 to 64
		m = $(NF - 2) == "201" || $(NF - 1) == "201" ? 4 : 1	# the number is before the word "Level", the counters are further away
	}
	if (m) print irq, m
}' "$R/proc/interrupts" | while read -r irq m; do put "$m" "$R/proc/irq/$irq/smp_affinity"; done

# As "now": what OpenWrt does. Version 1.0.22 had 0 and 4000 here, and an update does not restart the router
threaded=1 backlog=1000 wifi=a
case $way in
	apart) threaded=0 backlog=4000 wifi=$two ;;
	flows) threaded=0 backlog=4000 wifi=$two ;;
	one) threaded=0 backlog=4000 wifi=2 ;;
	soft) threaded=0 ;;
esac
for q in "$R"/sys/class/net/eth0/queues/rx-*; do
	case $way in
		apart|one) put $wifi "$q/rps_cpus" ;;
		flows) case "$q" in *[02468]) put 2 "$q/rps_cpus" ;; *) put $tx "$q/rps_cpus" ;; esac ;;
		stay) put 0 "$q/rps_cpus" ;;
		*) case "$q" in *[02468]) put 8 "$q/rps_cpus" ;; *) put 2 "$q/rps_cpus" ;; esac ;;
	esac
done
for d in "$R"/sys/class/net/*/phy80211; do	# what comes in over Wi-Fi: its radio takes it in, core 1 or 3 routes it
	for q in "${d%/phy80211}"/queues/rx-*; do put $wifi "$q/rps_cpus"; done
done
put $threaded "$R/sys/class/net/eth0/threaded"
put $backlog "$R/proc/sys/net/core/netdev_max_backlog"

# the program of two steps, when it runs: apart from the core that takes in and from the radio
m=f
case $way in apart|flows) m=$two ;; esac
[ $way = one ] && m=$free
for p in $(grep -l -e -twostep "$R"/proc/[0-9]*/cmdline 2>/dev/null); do
	p=${p%/cmdline}
	[ "$(cat "$p/comm" 2>/dev/null)" = uow ] || continue
	for t in "$p"/task/[0-9]*; do taskset -p $m "${t##*/}" >/dev/null 2>&1; done
done
[ $threaded = 1 ] || exit 0

# "threaded" makes eight small programs that empty the queues of the ethernet. Each belongs on the core of its interrupt, as OpenWrt
# does it. From 1.0.20 to 1.0.23 they could be anywhere, also on core 0 while the radio kept that one busy: then a queue ran full.
# napi/eth0-<number> takes in, the lowest number is queue 0. napi/eth0-0 is for what was sent, the last queue started first.
grep -H '^napi/eth0-[0-9]*$' "$R"/proc/[0-9]*/comm 2>/dev/null | sed 's|.*/proc/\([0-9]*\)/comm:napi/eth0-|\1 |' | awk -v way=$way -v three="$three" '
	{ pid[NR] = $1 + 0; id[NR] = $2 + 0 }
	END { split(three, c, " "); for (i = 1; i <= NR; i++) {
		n = 0
		for (j = 1; j <= NR; j++) if (id[i] ? id[j] && id[j] < id[i] : !id[j] && pid[j] < pid[i]) n++
		q = id[i] ? n : 3 - n
		print way == "stay" ? c[q % 3 + 1] : q % 2 ? 8 : 2, pid[i]
	} }' | while read -r m pid; do taskset -p "$m" "$pid" >/dev/null 2>&1; done
exit 0
