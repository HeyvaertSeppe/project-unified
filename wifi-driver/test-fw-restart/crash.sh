i=$(ls /sys/class/net | grep 'sta0$' | head -n1)
g=$(ip route | awk '/^default/{print $3; exit}')
[ -n "$g" ] && ping -c 3 $g >/dev/null || { echo "no ping to the router, nothing done" > /tmp/crash.txt; exit; }
f=/sys/kernel/debug/ieee80211/$(cat /sys/class/net/$i/phy80211/name)/ath10k/simulate_fw_crash
[ -e $f ] || { echo "no test switch, nothing done" > /tmp/crash.txt; exit; }
(sleep 5; echo hard > $f) &
ping -c 90 $g > /tmp/crash.txt
sh /usr/lib/wifi-driver/driver.sh status >> /tmp/crash.txt
logread | grep -i -e ath10k -e "$i" | tail -n 10 >> /tmp/crash.txt
sleep 60
ping -c 3 $g >/dev/null || reboot
