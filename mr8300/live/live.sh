#!/bin/sh
# Puts a new version of this project's own programs in place. Internet, Wi-Fi, DHCP, DNS and VPN are other programs, and go on.
# The router does this itself, with "Update". By hand: unpack mr8300-live.tgz on the router, and sh live.sh
# The new programs do not run? Then the former ones come back.
cd "$(dirname "$0")" || exit 1
OLD=/usr/lib/live-old BAD=/etc/unifi-openwrt/live-failed DOING=/tmp/update-doing.json
new=$(cat files/etc/ap-version) || exit 1
say() { logger -s -t live-update "$*"; }
end() {	# what the web page shows: nothing, or why it did not work
	printf '{"what":"","percent":0,"error":"%s","at":"%s"}' "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > $DOING.live && mv $DOING.live $DOING
	[ -z "$1" ] && exit 0
	say "$1"; exit 1
}

base=$(cat /etc/ap-base 2>/dev/null)
[ -z "$base" ] && [ "$(cat /etc/ap-version)" = 1.0.4 ] && base=@FIRST@	# the last version before there were packages like this
[ "$base" = "$(cat base)" ] || end "This package is for another OpenWrt. Install mr8300-update.bin."
need=$(du -sk files | cut -f1) free=$(df -k /overlay 2>/dev/null | awk 'END{print $4}')
[ "${free:-0}" -gt $((need * 3)) ] || end "There is not enough room for the new version. Nothing was changed."

pids() { pgrep -f '^(/usr/bin/uow |python3 /usr/lib/gateway/agent.py)' | sort | tr '\n' ' '; }
restart() {	# procd starts the access point half again ten seconds later; its service has other programs too, which stay
	rm -rf /usr/lib/gateway/__pycache__
	/etc/init.d/gateway restart
	# The access point half ends when its work of the moment is done. With a Wi-Fi that keeps failing that took
	# minutes, in which the former version went on: so after five seconds it has to go.
	local old=$(pgrep -f '^/usr/bin/uow -ap ') n=0
	kill $old 2>/dev/null
	while [ -n "$old" ] && kill -0 $old 2>/dev/null && [ $n -lt 5 ]; do n=$((n + 1)); sleep 1; done
	kill -9 $old 2>/dev/null
	# The router looks for a mesh itself (1.0.6 to 1.0.8): that program keeps the radios busy. procd starts it again.
	[ -z "$(uci -q get wireless.unifi_mesh)" ] || kill -9 $(pgrep -f '^/bin/sh /etc/unifi-openwrt/mesh.sh') 2>/dev/null
	/etc/init.d/gateway-web restart
}
healthy() {	# they answer, and are still the same ones some time later
	local was
	/usr/sbin/gateway status >/dev/null 2>&1 || return 1
	[ "$(uci -q get unifi-openwrt.main.web)" = 0 ] || wget -qO /dev/null http://127.0.0.1/api/hello || return 1
	was=$(pids); set -- $was; [ $# -ge $count ] || return 1
	sleep 12
	[ "$(pids)" = "$was" ]
}
count=$(pids | wc -w)

list=$(cd files && find . -type f | cut -c3-)
rm -rf $OLD; mkdir -p $OLD
for f in $list; do	# everything beside its place first: a full disk or a power cut here changes nothing
	mkdir -p "/${f%/*}" "$OLD/${f%/*}"
	{ [ ! -e "/$f" ] || cp -p "/$f" "$OLD/$f"; } && cp "files/$f" "/$f.new" || { for g in $list; do rm -f "/$g.new"; done; rm -rf $OLD; end "The new version could not be written. Nothing was changed."; }
done
sync
for f in $list; do mv "/$f.new" "/$f"; done
cp base /etc/ap-base
sync
restart
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
	sleep 4
	# The newer Wi-Fi driver is not used yet: that takes the Wi-Fi away for half a minute. The page has a button, and a start does it.
	healthy && { /etc/init.d/wifi-driver enable; rm -rf $OLD $BAD; say "version $new runs"; end ""; }
done

for f in $list; do [ -e "$OLD/$f" ] && mv "$OLD/$f" "/$f" || rm -f "/$f"; done
echo "$new" > $BAD
sync
restart
rm -rf $OLD
end "Version $new did not start well, so the former version is back."
