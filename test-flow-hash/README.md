# How many flows does the kernel see on the MR8300?

A test for the flow dissector and the out-of-band DSA tag of IPQ4019. [`hashproof.c`](hashproof.c) looks at received packets of `eth0` and counts
the different flow hashes: `today` as the kernel computes them, `fixed` with the protocol taken from the Ethernet header. It changes nothing.

```
wget -qO /tmp/h.sh https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/test-flow-hash/run.sh && sh /tmp/h.sh
```
