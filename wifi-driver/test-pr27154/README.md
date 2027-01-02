# Test driver for openwrt/openwrt#27154

The newer driver of [this folder](..) with the fix of [openwrt/openwrt#27154](https://github.com/openwrt/openwrt/pull/27154) (by Christopher Warta and
Rafal Boni, [`100-pr27154.patch`](100-pr27154.patch), moved from ath10k-7.2 to ath10k-6.18) instead of our `100-qca9982-80mhz.patch`. The other patches are the same.
Built with [`build.sh`](../build.sh) for ath79, OpenWrt 25.12.7. For a test on a TP-Link EAP245 v3 only; nothing of it is installed.

```
wget -qO /tmp/t.sh https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/wifi-driver/test-pr27154/test.sh && sh /tmp/t.sh
```

While the test driver runs, `sh /tmp/t.sh result` shows what runs and how wide it sends. `reboot` brings the installed driver back.
