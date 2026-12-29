#!/bin/sh
# A newer driver for the ath10k radios than OpenWrt has. The device always starts with OpenWrt's own one, and changes to this one
# before the Wi-Fi goes on. So whatever is wrong with it, the next start works: after four starts that broke off it stays away, and
# also when a radio is missing, its firmware keeps crashing, or the mesh is there only with the former one.
#   driver.sh boot | stop | new | old | status		"new" and "old" on a running device: the Wi-Fi is away for about half a minute
D=${D:-/usr/lib/wifi-driver}
K=${K:-/lib/modules/$(uname -r)}
MODS=${MODS:-"ath10k_core ath10k_pci"}	# in the order in which they go in
S=${S:-/etc/unifi-openwrt/wifi-driver}	# "try <times> <id>", "ok 0 <id>", "bad <why> <id>"; kept at an update, but for the same driver only
NOW=/var/run/wifi-driver		# which one runs: new, old, or none
CAL=/etc/unifi-openwrt/board-2.bin	# the maker's own data for the radio, when it was asked for on the page
FW=/lib/firmware/ath10k/QCA99X0/hw2.0/board-2.bin
WAIT=${WAIT:-300}
say() { logger -s -t wifi-driver "$*"; }
id() { cat $D/*.ko $CAL 2>/dev/null | md5sum | cut -c1-12; }
mark() { mkdir -p "${S%/*}"; echo "$1 $2 $(id)" > $S; sync; }
fits() { [ "$(cat $D/kernel 2>/dev/null)" = "$(uname -r)" ]; }

phys() {	# the radios of this driver: their places
	local p d
	for p in /sys/class/ieee80211/*; do
		[ -e "$p" ] || continue
		d=$(readlink -f "$p/device/driver"); d=${d##*/}
		case "$d" in ${MATCH:-ath10k*}) readlink -f "$p/device" ;; esac
	done
}
bound() {	# the same before they are ready: their firmware takes some seconds
	local p
	for p in /sys/bus/*/drivers/${MATCH:-ath10k*}/*; do
		[ -e "$p/uevent" ] && [ -L "$p" ] && [ "${p##*/}" != module ] && readlink -f "$p"
	done
}
linked() {
	local i
	for i in $(ls /sys/class/net | grep 'sta0$'); do iw dev "$i" link 2>/dev/null | grep -q '^Connected' && return 0; done
	return 1
}
meshed() {	# for two minutes: while the mesh changes its channel it is away for a moment
	local n=0
	until linked; do n=$((n + 1)); [ $n -le 10 ] || return 1; sleep $((WAIT / 25)); done
}
load() {	# folder; true when all radios are there again
	local n=0 m over= back= want=$(echo "$before" | grep -c .)
	for m in $MODS; do back="$m $back"; done
	for m in $back; do [ ! -d /sys/module/$m ] || rmmod $m || return 1; done
	# The maker's data only lies over OpenWrt's while the new driver starts: a restart always has OpenWrt's again.
	[ "$1" = "$D" ] && [ -s $CAL ] && [ -e $FW ] && mount --bind $CAL $FW && over=1
	# A radio whose chip names no country asks for that of the United States when its driver starts. At a start of the device
	# UniFi's country comes after that, and counts. On a running one Linux takes the two together, and then no other any more:
	# without a country first it goes as at a start.
	[ -z "$up" ] || { iw reg set 00; sleep 1; iw reg reload; sleep 1; }
	for m in $MODS; do insmod "$1/$m.ko" || { n=40; break; }; done
	while [ $n -lt 40 ]; do
		[ "$(phys | grep -c .)" -ge "$want" ] && break
		n=$((n + 1)); sleep 1
	done
	# They count on: phy0 is phy3 now, and cannot have its former name again. OpenWrt's settings know them by their place.
	[ -z "$over" ] || umount $FW
	[ $n -lt 40 ]
}
change() {	# new or old
	local from=$D up=
	[ "$1" = new ] || from=$K
	before=$(cat $NOW.radios 2>/dev/null)	# as they were at the start
	[ -n "$before" ] || before=$(bound)
	[ -n "$before" ] || before=$(phys)
	[ -n "$before" ] || { say "no radio of this kind"; return 2; }
	echo "$before" > $NOW.radios
	local n=0
	while [ $n -lt 20 ] && [ "$(phys | grep -c .)" -lt "$(echo "$before" | grep -c .)" ]; do n=$((n + 1)); sleep 1; done
	ls /sys/class/net | grep -q '^phy' && up=1
	[ -z "$up" ] || { wifi down; sleep 3; }
	load "$from"; local r=$?
	[ $r = 0 ] && { echo "$1" > $NOW; say "the $1 driver runs"; } || say "the $1 driver does not give all radios"
	[ -z "$up" ] || wifi up
	return $r
}
bad() {	# why, in one word
	if [ -s $CAL ]; then
		say "$1: without the maker's data for the radio now"
		mv $CAL $CAL.bad; start new; return
	fi
	mark bad "$1"
	say "back to OpenWrt's own driver: $1"
	change old || lost
}
lost() {	# no radio with OpenWrt's driver either: only a start helps, and that is with OpenWrt's. Not by itself when internet goes through here.
	echo none > $NOW
	say "the radios do not come back: a restart is needed"
	[ "$how" != boot ] && [ -e /etc/init.d/gateway ] || reboot
}
crashes() { dmesg | grep -c "firmware crashed"; }
watch() {	# a while later: is it as good as the former one?
	sleep $WAIT
	[ "$(cat $NOW 2>/dev/null)" = new ] || return
	[ "$(phys | grep -c .)" -ge "$(grep -c . $NOW.radios)" ] || { bad radio; return; }
	[ $(($(crashes) - $1)) -lt 3 ] || { bad crashes; return; }
	# An access point that hangs on the mesh, and does not have it: is it the driver?
	if [ "$(uci -q get wireless.unifi_mesh)" = wifi-iface ] && [ ! -e /etc/init.d/gateway ] && ! meshed; then
		say "no mesh with the new driver: is there one with the former?"
		change old || { lost; return; }
		sleep $WAIT
		local with=
		linked && with=1
		change new || { bad radio; return; }
		if [ -n "$with" ]; then		# the other side may just have come back: a restart of the router, a channel with radar
			say "yes: is it there with the new one now?"
			sleep $WAIT
			[ "$(cat $NOW 2>/dev/null)" = new ] || return
			meshed || { bad mesh; return; }
		fi
	fi
	mark ok 0
}
start() {	# at a start, or by hand
	local w n i
	fits || { say "this driver is for another OpenWrt"; return 1; }
	read -r w n i 2>/dev/null < $S
	[ "$i" = "$(id)" ] || { w= n=0; }
	if [ "$1" = boot ]; then
		[ "$w" = bad ] && return 0
		[ "$w" = try ] || n=0
		if [ "$n" -ge 4 ]; then			# not two: somebody may pull the plug a few times
			say "four starts broke off with the new driver"
			[ -s $CAL ] || { mark bad starts; return 0; }
			mv $CAL $CAL.bad; n=0	# it may be the data
		fi
	else n=0; fi
	mark try $((n + 1))
	[ "$(cat $S 2>/dev/null)" = "try $((n + 1)) $(id)" ] || { say "it cannot be written down that this is a try, so not now"; return 1; }
	c=$(crashes)
	change new; r=$?
	[ $r = 2 ] && { rm -f $S; return 1; }
	[ $r = 0 ] || { bad radio; return 1; }
	(watch "$c") </dev/null >/dev/null 2>&1 &
}
lock() { mkdir $NOW.lock 2>/dev/null || { say "busy"; exit 1; }; trap 'rmdir $NOW.lock' EXIT; }
how=$1
case "$1" in
boot) lock; start boot ;;
stop) read -r w n i 2>/dev/null < $S; [ "$w" != try ] || mark try 0 ;;	# switched off as it should be: that start did not break off
new) lock; start new ;;
old) lock; mark bad choice; [ "$(cat $NOW 2>/dev/null)" != new ] || change old || lost ;;
status) read -r w n i 2>/dev/null < $S; [ "$i" = "$(id)" ] || w= n=; fits || w=other; echo "$(cat $NOW 2>/dev/null || echo old) ${w:-none} ${n:-0} $([ -s $CAL ] && echo maker || echo openwrt)" ;;
esac
