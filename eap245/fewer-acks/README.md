# Fewer confirmations over the air

A computer confirms every second packet of a download with a small packet of its own (a TCP ACK). At 200 Mbps that is some 9000 a second,
and each one costs an access point with one processor core about as much work as a large one. But a confirmation says "I have everything
up to here", so a later one takes the place of those before it.

`fewer_acks.ko` looks at what comes in from the cable. While there are more than 1000 confirmations a second, it keeps one for 3 milliseconds
at most, and sends on only the last of up to eight. CAKE in Linux has the same idea, as `ack-filter`.

- **Only the plainest are touched**: no data, no other flag than ACK, no option but a timestamp. Those that say that something is missing
  (the same number once more, or SACK) go on at once, and none of them is lost.
- **When it runs**: on an access point that is a [wireless bridge](../README.md), 20 seconds after the mesh came up. When three starts in a
  row break off within three minutes after that, it stays away.
- **Off**: `uci set unifi-openwrt.main.fewer_acks=0; uci commit; reboot`. What it did: `cat /sys/module/fewer_acks/parameters/left_out`.

`fewer_acks.c` is the source (GPL-2.0). The result, [`fewer_acks.ko`](../files/usr/lib/fewer-acks/fewer_acks.ko), was made with the
[SDK of OpenWrt 25.12.7 for ath79/generic](https://downloads.openwrt.org/releases/25.12.7/targets/ath79/generic/) and only fits its kernel.
In the folder of the SDK (`L` = its `build_dir/target-*/linux-*/linux-6.12.122`, with the `bin` folder of its toolchain in `PATH`):

```
make -C $L ARCH=mips CROSS_COMPILE=mips-openwrt-linux-musl- KERNELRELEASE=6.12.122 M=<this folder> modules
mips-openwrt-linux-musl-strip --strip-debug fewer_acks.ko
```
