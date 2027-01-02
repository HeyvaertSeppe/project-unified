#!/bin/sh
# Tries the fix of openwrt/openwrt#27154 on a TP-Link EAP245 v3. Everything is in /tmp: a restart has the installed driver again.
#   sh test.sh           load the test driver (the Wi-Fi, and so the mesh, is away for about a minute)
#   sh test.sh result    what runs, and how wide it sends (start a speed test first)
T=/tmp/t240
U=https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/wifi-driver/test-pr27154
if [ "$1" = result ]; then
	if [ -e /sys/module/ath10k_core/parameters/fwrate_nss ]; then echo "driver: the test driver"; else echo "driver: NOT the test driver"; fi
	for i in $(ls /sys/class/net | grep 'sta0$'); do iw dev "$i" link | grep -iE 'freq|signal|bitrate'; done
	tail -n 4 $T/log
	echo "Done testing? Type: reboot"
	exit 0
fi
[ "$(cat /tmp/sysinfo/board_name)" = tplink,eap245-v3 ] || { echo "Only for the EAP245 v3."; exit 1; }
[ -e /usr/lib/wifi-driver/driver.sh ] || { echo "Update the access point first."; exit 1; }
mkdir -p $T && cd $T || exit 1
for f in sha256sums.txt ath10k_core.ko ath10k_pci.ko kernel; do wget -qO $f $U/$f || { echo "Download of $f failed."; exit 1; }; done
sha256sum -c sha256sums.txt >/dev/null || { echo "The download is damaged."; exit 1; }
[ "$(cat kernel)" = "$(uname -r)" ] || { echo "Made for another version of OpenWrt."; exit 1; }
# a copy of TP-Link's radio data, if it is in use: the installed one is not touched
rm -f $T/board-2.bin; [ ! -s /etc/unifi-openwrt/board-2.bin ] || cp /etc/unifi-openwrt/board-2.bin $T/board-2.bin
echo "Loading the test driver. This connection can freeze for a minute. Wait a few minutes if needed, log in again and run: sh /tmp/t.sh result"
(trap '' HUP; D=$T S=$T/state CAL=$T/board-2.bin sh /usr/lib/wifi-driver/driver.sh new > $T/log 2>&1 &)
