#!/bin/sh
# Linksys MR8300, OpenWrt 25.12.7: counts the flow hashes of received packets for 30 seconds. Reads only; nothing stays.
U=https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/test-flow-hash
[ "$(uname -r)" = 6.12.122 ] || { echo "Made for another version of OpenWrt."; exit 1; }
mkdir -p /tmp/hashproof && cd /tmp/hashproof || exit 1
for f in hashproof.ko sha256sums.txt; do wget -qO $f $U/$f || { echo "Download of $f failed."; exit 1; }; done
sha256sum -c sha256sums.txt >/dev/null || { echo "The download is damaged."; exit 1; }
insmod ./hashproof.ko || exit 1
echo "Counting for 30 seconds. Browse or run a speed test now."
sleep 30
p=/sys/module/hashproof/parameters
echo "packets=$(cat $p/packets) today=$(cat $p/today) fixed=$(cat $p/fixed)"
rmmod hashproof
