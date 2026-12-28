# What keeps the processor busy?

The EAP245 has one processor core. This shows which part of the software uses it while data goes over the mesh. It is for finding out
what can be made faster; you do not need it for normal use.

1. Log in with SSH and paste this:

   ```
   wget -qO- https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/eap245/measure/measure.sh | sh
   ```
2. When it says so, start a speed test on a computer behind the access point.
3. Copy what it prints.

It changes no setting. For 6 seconds a small kernel module notes about 1000 times a second where the processor is; then the module and the
files are removed again. It only works with the version of OpenWrt it was made for, and does nothing on another one.

| File | What |
|---|---|
| `measure.sh` | the measurement |
| `uowprof.c`, `Makefile`, `uowprof.ko` | the kernel module: source (GPL-2.0) and result, made with the SDK of OpenWrt 25.12.7 for ath79/generic |
| `map.gz` | names of the functions in OpenWrt 25.12.7's kernel and modules, from its `kernel-debug.tar.zst`; `ath10k_core+` is the driver in [wifi-driver](../../wifi-driver), `fewer_acks` [ours](../fewer-acks). They fit versions 1.1.15 and 1.1.17 of the software |
