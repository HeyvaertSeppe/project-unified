#!/bin/sh
# Spreads the work of the network over the four cores of this router.
#
# Without this every interrupt arrives at core 0: 450 Mbps from the internet and 400 to the mesh were possible, but only 200 through both.
# And what comes in waits in the ethernet's own memory, which has room for 128 packets: full after 1.5 ms at 1 Gbps, and then the rest is
# lost. In OpenWrt a program (napi/eth0-..) takes them out, and that waits for its turn behind other programs. Now:
#	core 3	takes in what the ethernet receives, at once in its interrupt, and passes it on. Nothing else of the network is here
#	core 0	the radio of channel 100 and up (its interrupt goes through PCIe and cannot be moved), and 2.4 GHz
#	core 2	the radio of channel 36 to 64
#	core 0 to 2	the way through the router and into the air, but not on the core of a radio with an access point on the mesh: that
#			one has enough to do
#
# "cores.sh setup" makes OpenWrt call this instead of its own script, and after each new Wi-Fi interface. Take the two links away and
# restart, and the former state is there again.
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

way=7		# the cores that route: 1 = core 0, 2 = core 1, 4 = core 2, 8 = core 3
for i in "$R"/sys/class/net/*.sta*/phy80211; do		# an access point on the mesh, for example phy1-ap4.sta1
	[ -e "$i" ] || continue
	case $(readlink -f "$i") in */a800000.wifi/*) way=$((way & 3)) ;; *) way=$((way & 6)) ;; esac
done
case $way in 6) two=4 ;; 2) two=2 ;; *) two=1 ;; esac		# besides core 1

# number of the interrupt, and the core for it
awk -v two=$two '$1 ~ /^[0-9]+:$/ {
	irq = $1; sub(":", "", irq); name = $NF; m = 0
	if (name ~ /ethernet:rxq[0-9]+$/) m = 8			# rxq0, 2, 4, 6 are in use
	else if (name ~ /ethernet:txq[0-9]+$/) {		# txq0, 4, 8, 12
		q = name; sub(/.*q/, "", q); m = int(q / 4) % 2 ? two : 2
	} else if (name == "ath10k_ahb") {		# 200 is 2.4 GHz, 201 is channel 36 to 64
		m = $(NF - 2) == "201" || $(NF - 1) == "201" ? 4 : 1	# the number is before the word "Level", the counters are further away
	}
	if (m) print irq, m
}' "$R/proc/interrupts" | while read -r irq m; do put "$m" "$R/proc/irq/$irq/smp_affinity"; done

put 0 "$R/sys/class/net/eth0/threaded"
for d in "$R/sys/class/net/eth0" "$R"/sys/class/net/*/phy80211; do	# what comes in, by the cable and over Wi-Fi
	for q in "${d%/phy80211}"/queues/rx-*; do put $way "$q/rps_cpus"; done
done
put 4000 "$R/proc/sys/net/core/netdev_max_backlog"	# packets between core 3 and the next one; 1000 is 12 ms at 1 Gbps
exit 0
