#!/bin/bash
# Makes ath79/*.ko (EAP245, EAP225) and ipq40xx/*.ko (MR8300): the newest ath10k-ct driver, in the way in which OpenWrt 25.12.7 builds
# its own, and with OpenWrt's patches. They fit only that OpenWrt: the file "kernel" says which one, and the device compares it.
#   ./build.sh [ath79 | ipq40xx]        needs Linux, curl, git, make, patch, zstd; the results are in the repository already
#   SDK=<folder with ath79 and ipq40xx>  OPENWRT=<checkout>  CT=<clone of ath10k-ct>  BACKPORTS=<file>       what is already there
# A check of this script: with COMMIT=bb84e1597474a6db26f7681d6765fd3e69fff37e it makes the same machine code as in OpenWrt's packages.
set -euo pipefail
cd "$(dirname "$0")"
V=25.12.7 LINUX=6.12.122 COMMIT=${COMMIT:-ef1f51b0117ff87aecae81f08dd840692d65c2d0}	# ath10k-ct of 2026-12-11; OpenWrt has bb84e15 of 2025-12-01
HERE=$PWD W=${WORK:-$PWD/build}; mkdir -p "$W"
OPENWRT=${OPENWRT:-$W/openwrt} CT=${CT:-$W/ath10k-ct}
[ -d "$OPENWRT" ] || git clone -q --depth 1 -b v$V https://github.com/openwrt/openwrt "$OPENWRT"
[ -d "$CT" ] || git clone -q https://github.com/greearb/ath10k-ct "$CT"
P=$OPENWRT/package/kernel
val() { sed -n "s/^$1:=//p" "$P/mac80211/Makefile" | head -n 1; }
if [ -z "${BACKPORTS:-}" ]; then
	BACKPORTS=$W/backports.tar.zst; n=backports-$(val PKG_VERSION).tar.zst
	[ -e "$BACKPORTS" ] || curl -fsSL -o "$BACKPORTS" "https://github.com/openwrt/backports/releases/download/backports-v$(val PKG_VERSION)/$n"
fi
echo "$(val PKG_HASH)  $BACKPORTS" | sha256sum -c

for T in ${1:-ath79 ipq40xx}; do
	if [ -n "${SDK:-}" ]; then S=$SDK/$T; else
		S=$W/sdk-$T U=https://downloads.openwrt.org/releases/$V/targets/$T/generic
		if [ ! -d "$S" ]; then
			n=$(curl -fsS "$U/sha256sums" | sed -n 's/.*\*\(openwrt-sdk-.*\.tar\.zst\)$/\1/p')
			curl -fsS -o "$W/$n" "$U/$n"; (cd "$W" && curl -fsS "$U/sha256sums" | grep " \*$n\$" | sha256sum -c)
			mkdir "$S"; tar --zstd -xf "$W/$n" -C "$S" --strip-components=1; rm "$W/$n"
		fi
	fi
	K=$(ls -d "$S"/staging_dir/toolchain-*) L=$(ls -d "$S"/build_dir/target-*/linux-*/linux-$LINUX)
	case $T in ath79) A=mips C=mips-openwrt-linux-musl-;; *) A=arm C=arm-openwrt-linux-muslgnueabi-;; esac
	export STAGING_DIR=$S/staging_dir PATH=$K/bin:$PATH
	B=$W/$T; BD=$B/backports; mkdir -p "$B"
	MK=(ARCH=$A CROSS_COMPILE=$C KBUILD_HAVE_NLS=no KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=buildhost KBUILD_BUILD_VERSION=0 CONFIG_SHELL=/bin/bash V= cmd_syscalls= KERNELRELEASE=$LINUX)
	if [ ! -e "$BD/.ready" ]; then		# the Wi-Fi part of the kernel, for its headers and the list of what it offers
		rm -rf "$BD"; mkdir "$BD"; tar --zstd -xf "$BACKPORTS" -C "$BD" --strip-components=1
		for d in build subsys ath ath5k ath9k ath10k ath11k ath12k rt2x00 mt7601u mwl brcm rtl; do
			for f in "$P/mac80211/patches/$d"/*.patch; do [ ! -e "$f" ] || patch -d "$BD" -p1 -s -f < "$f"; done
		done
		cd "$BD"; rm -rf include/linux/ssb include/linux/bcma include/net/bluetooth
		rm -f include/linux/{cordic,crc8,eeprom_93cx6,wl12xx,mhi}.h include/net/ieee80211.h backport-include/linux/bcm47xx_nvram.h
		for o in WLAN CFG80211_CERTIFICATION_ONUS MAC80211_RC_MINSTREL MAC80211_RC_MINSTREL_HT MAC80211_RC_MINSTREL_VHT MAC80211_RC_DEFAULT_MINSTREL WLAN_VENDOR_ATH MAC80211_MESH \
			MAC80211_LEDS CFG80211_DEBUGFS MAC80211_DEBUGFS ATH_CARDS ATH9K_DEBUGFS ATH9K_HTC_DEBUGFS ATH10K_DEBUGFS ATH10K_LEDS ATH_USER_REGD ATH_REG_DYNAMIC_USER_REG_HINTS \
			ATH9K_DFS_CERTIFIED ATH10K_DFS_CERTIFIED ATH9K_PCI; do echo "CPTCFG_$o=y"; done > .config
		[ $T = ipq40xx ] && echo CPTCFG_ATH10K_AHB=y >> .config || echo CPTCFG_ATH9K_AHB=y >> .config
		for o in CFG80211 MAC80211 ATH_COMMON ATH9K ATH9K_COMMON ATH10K ATH10K_PCI; do echo "CPTCFG_$o=m"; done >> .config
		echo x > compat_version
		O=("${MK[@]}" KCFLAGS=-fno-caller-saves "EXTRA_CFLAGS=-I$BD/include" "KLIB_BUILD=$L" MODPROBE=true "KLIB=$B/klib" KERNEL_SUBLEVEL=12 KBUILD_LDFLAGS_MODULE_PREREQ=)
		{ make "${O[@]}" allnoconfig && make -j"$(nproc)" "${O[@]}" modules; } > "$B/backports.log" 2>&1 || { tail -20 "$B/backports.log"; exit 1; }
		H=$B/inc; rm -rf "$H"; mkdir -p "$H/mac80211/ath" "$H/mac80211-backport"
		cp -r net/mac80211/*.h include/* "$H/mac80211/"; cp -r backport-include/* "$H/mac80211-backport/"; cp drivers/net/wireless/ath/*.h "$H/mac80211/ath/"
		rm -f "$H/mac80211-backport/linux/module.h"; touch .ready; cd "$HERE"
	fi
	D=$B/driver; rm -rf "$D"; mkdir "$D"; git -C "$CT" archive "$COMMIT" ath10k-6.18 | tar -xf - -C "$D"; cp "$B"/inc/mac80211/ath/*.h "$D/"
	for f in "$P"/ath10k-ct/patches/*.patch; do		# they are for each version of the driver in there; only one of them is used
		patch -d "$D" -p1 -s -f -r - --no-backup-if-mismatch < "$f" > "$B/patch.log" 2>&1 || true
		case "$COMMIT:${f##*/}" in ef1f51b*:005-*) continue ;; esac		# one part of it (in wmi.c) is in the newer source already
		[ -z "$(grep -A3 'ath10k-6\.18' "$B/patch.log" | grep FAILED)" ] || { cat "$B/patch.log"; exit 1; }
	done
	case $COMMIT in ef1f51b*) for f in "$HERE"/patches/all/*.patch "$HERE/patches/$T"/*.patch; do	# repairs; each says what for and from where
		[ ! -e "$f" ] || patch -d "$D" -p1 -s -F0 < "$f"
	done ;; esac
	F="-nostdinc -isystem $(${C}gcc -print-file-name=include) -I$D -I$B/inc/mac80211-backport/uapi -I$B/inc/mac80211-backport -I$B/inc/mac80211/uapi -I$B/inc/mac80211"
	F="$F -include backport/autoconf.h -include backport/backport.h -DCONFIG_MAC80211_MESH -DCONFIG_ATH10K_AHB -DSTANDALONE_CT -DCONFIG_MAC80211_DEBUGFS -DCONFIG_ATH10K_DEBUGFS"
	F="$F -DCONFIG_ATH10K_DFS_CERTIFIED -DCONFIG_ATH10K_LEDS"
	make -j"$(nproc)" -C "$L" "${MK[@]}" KCFLAGS="-ffile-prefix-map=$D=ath10k-ct -fno-caller-saves" "KBUILD_EXTRA_SYMBOLS=$BD/Module.symvers" CONFIG_ATH10K=m CONFIG_ATH10K_PCI=m \
		CONFIG_ATH10K_CE=y CONFIG_ATH10K_AHB=m CONFIG_ATH10K_DEBUGFS=y CONFIG_MAC80211_DEBUGFS=y CONFIG_ATH10K_LEDS=y "M=$D/ath10k-6.18" "NOSTDINC_FLAGS=$F" modules > "$B/driver.log" 2>&1 ||
		{ tail -20 "$B/driver.log"; exit 1; }
	! grep -i undefined "$B/driver.log" || exit 1
	O=${OUT:-$HERE}/$T; mkdir -p "$O"
	for m in core pci; do
		cp "$D/ath10k-6.18/ath10k_$m.ko" "$O/"; CROSS=$C bash "$S/scripts/strip-kmod.sh" "$O/ath10k_$m.ko"
	done
	echo $LINUX > "$O/kernel"; (cd "$O" && sha256sum *.ko)
done
