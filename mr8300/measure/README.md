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
