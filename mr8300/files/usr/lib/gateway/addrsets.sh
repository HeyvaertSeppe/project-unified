#!/bin/sh
# Fills the sets that stand for "the addresses (or networks) of an interface". Runs after every change of an address.
exec 9>/tmp/addrsets.lock; flock 9
[ -f /etc/gateway/addrsets ] || exit 0
while read -r set which kind fam dev; do
	list=$(ip -o "-$fam" addr show dev "$dev" scope global 2>/dev/null | awk '{for (i = 1; i < NF; i++) if ($i == "inet" || $i == "inet6") print $(i+1)}')
	[ "$which" = ALL ] || list=$(echo "$list" | head -n 1)
	# nft itself turns 192.168.1.1/24 into its network
	[ "$kind" = ADDR ] && list=$(echo "$list" | sed 's|/.*||')
	echo "flush set inet gateway $set"
	[ -n "$list" ] && echo "add element inet gateway $set { $(echo $list | tr ' ' ',') }"
done < /etc/gateway/addrsets > /tmp/addrsets.nft
nft -f /tmp/addrsets.nft; rc=$?
# What comes in over Wi-Fi (and over the mesh) reaches the fast path of firewall.nft by its network, not by a port. Without these only the
# download of such a device went that way, and its upload and its answers went past all the rules, packet by packet.
while read -r dev; do
	[ -e "/sys/class/net/$dev" ] && nft "add flowtable inet gateway fast { devices = { \"$dev\" }; }" 2>/dev/null
done < /etc/gateway/fastpath 2>/dev/null
exit $rc
