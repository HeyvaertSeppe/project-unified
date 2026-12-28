#!/bin/sh
# Spreads the work of the network over the four cores of this router.
#
# Without this every interrupt arrives at core 0, and OpenWrt's own script (packet-steering.uc) gives the ethernet's further work to core 0
# too. So one core did all of internet -> Wi-Fi: 450 Mbps from the internet and 400 to the mesh were possible, but only 200 through both.
# Now:	core 0	the radio of channel 100 and up (its interrupt goes through PCIe and cannot be moved), and 2.4 GHz
#	core 2	the radio of channel 36 to 64
#	core 1 and 3	the ethernet: one takes a packet in, the other routes it. They change places for each next queue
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
	[ "$ACTION" = add ] && [ -e "$R/sys/class/net/$INTERFACE/phy80211" ] || exit 0
fi
[ -e "$R/sys/bus/cpu/devices/cpu3" ] || exit 0

put() { [ "$(cat "$2" 2>/dev/null)" = "$1" ] || echo "$1" > "$2"; } 2>/dev/null

# number of the interrupt, and the cores for it (1 = core 0, 2 = core 1, 4 = core 2, 8 = core 3)
awk '$1 ~ /^[0-9]+:$/ {
	irq = $1; sub(":", "", irq); name = $NF; m = 0
	if (name ~ /ethernet:[rt]xq[0-9]+$/) {		# four of each are in use: rxq0, 2, 4, 6 and txq0, 4, 8, 12
		q = name; sub(/.*q/, "", q); m = int(q / (name ~ /:rxq/ ? 2 : 4)) % 2 ? 8 : 2
	} else if (name == "ath10k_ahb") {		# 200 is 2.4 GHz, 201 is channel 36 to 64
		m = $(NF - 2) == "201" || $(NF - 1) == "201" ? 4 : 1	# the number is before the word "Level", the counters are further away
	}
	if (m) print irq, m
}' "$R/proc/interrupts" | while read -r irq m; do put "$m" "$R/proc/irq/$irq/smp_affinity"; done

for q in "$R"/sys/class/net/eth0/queues/rx-*; do
	case "$q" in *[02468]) put 8 "$q/rps_cpus" ;; *) put 2 "$q/rps_cpus" ;; esac
done
for d in "$R"/sys/class/net/*/phy80211; do	# what comes in over Wi-Fi: its radio takes it in, core 1 or 3 routes it
	for q in "${d%/phy80211}"/queues/rx-*; do put a "$q/rps_cpus"; done
done
# As OpenWrt has them. Version 1.0.22 had 0 and 4000 here, and an update does not restart the router
put 1 "$R/sys/class/net/eth0/threaded"
put 1000 "$R/proc/sys/net/core/netdev_max_backlog"

# "threaded" makes eight small programs that empty the queues of the ethernet. Each belongs on the core of its interrupt, as OpenWrt
# does it. From 1.0.20 to 1.0.23 they could be anywhere, also on core 0 while the radio kept that one busy: then a queue ran full.
# napi/eth0-<number> takes in, the lowest number is queue 0. napi/eth0-0 is for what was sent, the last queue started first.
grep -H '^napi/eth0-[0-9]*$' "$R"/proc/[0-9]*/comm 2>/dev/null | sed 's|.*/proc/\([0-9]*\)/comm:napi/eth0-|\1 |' | awk '
	{ pid[NR] = $1 + 0; id[NR] = $2 + 0 }
	END { for (i = 1; i <= NR; i++) {
		n = 0
		for (j = 1; j <= NR; j++) if (id[i] ? id[j] && id[j] < id[i] : !id[j] && pid[j] < pid[i]) n++
		print (n + !id[i]) % 2 ? 8 : 2, pid[i]
	} }' | while read -r m pid; do taskset -p "$m" "$pid" >/dev/null 2>&1; done
exit 0
