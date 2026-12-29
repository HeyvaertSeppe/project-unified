# Where do packets wait or get lost?

The router alone is fast on the internet, and the mesh alone is fast, but both together are not? This looks in the router, during a
speed test, where packets are lost or have to wait: at the network ports, between the processor cores, in the queue of the mesh or in
the air. You do not need it for normal use.

1. Log in with SSH on the **MR8300** and paste this:

   ```
   wget -qO- https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/mr8300/measure/measure.py | python3 -
   ```
2. When it says so, start the *Speed test* on the page of the access point behind the mesh.
3. Copy what it prints.

It changes no setting, and leaves nothing behind on the router. What it prints has no addresses, names or passwords in it.

## Which functions keep the cores busy?

Add the word `functions` at the end:

   ```
   wget -qO- https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/mr8300/measure/measure.py | python3 - functions
   ```

It only works with the kernel of now (6.12.122, OpenWrt 25.12.7) on this router; on anything else it says so and goes on without. For 6 seconds a
small kernel module (`uowprof.ko`) notes about 1000 times a second per core where the processor is: in which function, and which
function called it, and which program had the turn. The module is removed again afterwards, also when the command is stopped with
Ctrl-C. Without the word it works as before.

It prints per core the share of idle time and of programs, the functions with 2 % or more of the looks, who had the turn, and who
called the functions that lock, copy, checksum or clean the cache.

| File | What |
|---|---|
| `measure.py` | the measurement; with the word `functions` it also gets the module and the names |
| `uowprof.c`, `Makefile`, `uowprof.ko` | the kernel module: source (GPL-2.0) and result, made for OpenWrt 25.12.7 with kernel 6.12.122 |
| `map.gz` | names of the functions of that kernel and of the driver modules (`gzip -9n` of the list); `ath10k_core+` is our newer driver, used when `/var/run/wifi-driver` says `new` |
