# Project UniFied: TP-Link EAP245 as a UniFi access point

An image that turns a TP-Link Omada EAP245 into an access point that UniFi Network sees as a **UAP-AC-Pro**, the UniFi model closest to it:
same family of processor, Wi-Fi 5, two radios. Everything runs on the access point itself. It consists of OpenWrt 25.12.7,
[unifi-openwrt](https://github.com/antoniocosta/unifi-openwrt) (GPL-2.0-or-later) and a few settings; no Ubiquiti software.

> **Status: tested on a real EAP245 v3** by the maker of this project. **The v1 is not tested.**
>
> In a virtual machine with simulated radios, with a real UniFi Network 10.6, this was tried step by step, and worked: finding the controller in four different networks, adopting, settings,
> restart, forget and adopt again, a Wi-Fi network on a VLAN, WPA Enterprise with a login server, signing in on the web page, the rescue mode below up to the last command, and updating from the
> page and with UniFi's *Update* button, up to the writing of the flash. Being offered as mesh parent, and the *Update* button with little memory, were tried there too. On the real v3, meshing to a real [MR8300](../mr8300/README.md) works too, as a [wireless bridge](#wireless-bridge-for-a-switch) with all VLANs. There is no report from a real access point yet about the button that puts TP-Link's firmware back.
> Begin with one EAP245 that you can do without for a while.

## Which one do you have?

Look at the label on the back, and press the name of the file to download it.

| | |
| --- | --- |
| **v3** | [`eap245v3-install.bin`][eap245v3-install.bin] (tested) |
| **v1** | [`eap245v1-install.bin`][eap245v1-install.bin] (not tested) |
| **v4**, or anything else | **do not install**: other hardware, OpenWrt does not support it |

## Install

You need a computer on the same network, and the EAP245 on its power supply or PoE.

1. **Reset it** (hold the button for some 10 seconds), find its address in your router, open `http://<address>`, and set a user name and password.
   Under *System* or *Management*, turn on **SSH**. The firmware of TP-Link must be 2.3.0 or later; update it first if not.
2. **Allow the image**, with the user name from step 1 (not `root`), and leave that window open:

       ssh -o HostKeyAlgorithms=+ssh-rsa <user>@<address>
       cliclientd stopcs

   TP-Link's firmware has only an old type of key. Without the option, `ssh` says *no matching host key type found. Their offer: ssh-rsa,ssh-dss*.
   Another message? *no matching key exchange method*: add `-o KexAlgorithms=+diffie-hellman-group14-sha1,diffie-hellman-group1-sha1`.
   *no matching cipher*: add `-o Ciphers=+aes128-cbc,3des-cbc`.
3. **Install**: on the web page, *System, Firmware Update*, choose the file for your version: [v3][eap245v3-install.bin] or [v1][eap245v1-install.bin]. Wait five minutes. Do not cut the power.
   Does it say *bad file*? Restart it and repeat step 2, then try at once; keep the short file name.
4. **Adopt it.** Within some two minutes the light is steady orange, and the access point is in UniFi under *UniFi Devices*: press **Adopt**.
   It has found your controller by itself. The Wi-Fi networks come from UniFi from then on.

Then open its [web page](#the-web-page) once and choose a password, or let UniFi do that: adopting sets a device login of its own.

The port of your switch: the network of the access points as native network, and the VLANs of your Wi-Fi networks tagged.

## How it finds the controller

By itself, whatever your network is called: it gets its own address from your router (DHCP) and looks around from there. With the access point on
192.168.1.2 and the controller on 192.168.1.200, or on any other address in the same network, there is nothing to fill in. If the controller gets another
address later, the access point finds it again and goes on, some three minutes later. It only ever follows the controller that adopted it.

Is the controller in **another network** (another VLAN, another building)? Do one of these:

- on the access point's web page, *Settings*, give the controller's address; or by SSH: `unifi 192.168.20.10`
- once for all your access points: let your router name the controller, by **DHCP option 43** (in UniFi: *Settings, Networks*, the network, *DHCP*,
  *Option 43 Application Server Address*), or by a DNS name **`unifi`** for that address

## The web page

`http://<address of the access point>`, user **admin**, password **admin**. It asks for a password of your own at once, and shows nothing before that. The
same password is for SSH (`ssh root@<address>`). Once adopted, admin/admin no longer works; UniFi's device login does (*Device SSH
Authentication* in the settings of UniFi), next to your own.

| | |
| --- | --- |
| Overview | adopted or not, address, Wi-Fi networks, channels, clients, cable |
| Speed test | download, upload and delay of the access point itself, live ([more](../README.md#speed-test)) |
| Firmware | [new versions](#updates), [installing a file by hand](#update-by-hand), and the button [back to TP-Link's firmware](#back-to-tp-links-firmware) |
| Settings | the controller (found by itself, or an address of your choice), [updates](#updates) on, automatic or off, password, restart, back to the first settings |
| Log | what it is doing |

It is plain HTTP, like the page of many access points: use it in your own network only. To have none:
`uci set unifi-openwrt.main.web=0; uci commit; /etc/init.d/eap245-web restart`

## SSH

Not needed, but there: `ssh root@<address>`, after you chose a password on the web page.

- *REMOTE HOST IDENTIFICATION HAS CHANGED*? Normal after installing: the new software makes its own key, and your computer still knows the old one
  for this address. On your computer: `ssh-keygen -R <address>`, connect again and answer `yes`. The same after the first settings were put back, and
  each time you start the rescue mode (`ssh-keygen -R 192.168.1.1`). If you did none of these, find out first what has that address.
- *no matching host key type found. Their offer: ssh-rsa,ssh-dss*? Then TP-Link's firmware is still on it (go back to step 2), or it is the address
  of another device. The new image does not need the option.

Commands: `unifi status`, `unifi log`, `unifi auto` (find the controller), `unifi <address>` (use this one), and `unifi forget` before another controller
adopts it.

## What to expect

According to unifi-openwrt (its README has the whole list):

- **Wi-Fi**: networks with WPA2/WPA3, hidden, guests, client isolation, VLANs, schedules, speed limits, channel, width and power, fast
  roaming, block and reconnect, clients with signal and traffic, statistics, locate, restart.

Added here (`unifi-openwrt.patch`):

- **WPA Enterprise** (WPA2) with your own RADIUS servers, accounting, and a VLAN per user from RADIUS. UniFi does not offer WPA3 Enterprise
  to a UAP-AC-Pro.
- **Meshing in both directions**, on 5 GHz, when it is on in UniFi. Without a cable for 20 seconds the access point looks for
  another one; with a cable, or a mesh link of its own, it serves others. All VLANs go along. As soon as a cable is back the wireless link goes.
  A device on the second socket counts as a cable too, so leave both sockets empty on a meshed access point, and use a power adapter or a
  PoE injector without network. How to choose the parent: [Meshing](#meshing).
- **Wireless bridge for a switch**: only receives, over the mesh, and gives all VLANs to a switch on its second socket, with a powerline
  adapter on the first as a reserve ([how](#wireless-bridge-for-a-switch)).
- **Updates**: UniFi's *Update* button installs the newest version from here ([more](#updates)).

Does not work: DFS events, the debug terminal, WPA3 Enterprise.

## Meshing

1. In UniFi, *Settings, WiFi*: **Wireless Meshing** on.
2. The access point that has the **cable** is the parent: *UniFi Devices*, that access point, *Settings*, **Mesh Parent** on. Did you adopt it with version 1.1.2 or older? Then turn *Mesh Parent* off, *Apply Changes*, turn it on,
   *Apply Changes*, once: UniFi only then writes it down.
3. Wait some ten minutes with both access points on, within reach of each other. UniFi only offers a parent that has *heard* the other one. With clients on its Wi-Fi an access point listens one channel at a time, which takes longer, and not while the Wi-Fi is busy.
4. Which parent? *Overview* on the page of the access point without a cable, at **Connect to**: all parents it hears, by name, and yours has *Your router* in front. Or choose it in UniFi: that access point, *Settings*. The page goes first.

**On its own** (*Automatic*) it does as UniFi's access points do: they all put their name, their model and "this is a mesh" in what they broadcast, also when the mesh is hidden, and it goes by that. A
[wireless bridge](#wireless-bridge-for-a-switch) takes your router. Only when it has not heard that for a minute, another access point will do, but never one that hangs on its own switch: that leads nowhere, or round in a circle.

**An access point without a cable that has Wi-Fi itself** (from 1.1.12 on), such as an EAP225 in the garden or at the end of the house, does both at once: it is on the mesh, and broadcasts your Wi-Fi networks on 2.4 and 5 GHz.

- **Your router goes first.** Over another access point everything goes through the air twice on the same radio, so it can only do about half. That one also has less left for its own devices or its switch.
- **Find the fastest**, on *Overview* at **Mesh**, measures each access point with a mesh that it hears, down and up to your router, and takes another one than the router only when that is at least 15 percent faster. It does this by itself too: a few minutes after it came on the mesh, and at night when a new one appeared. It takes about a minute for each, with its Wi-Fi away for up to half a minute some times. It needs a router that answers the test: an MR8300 from 1.0.16 on.
- **The chosen one falls away?** After 40 seconds any other one will do. It goes back when the chosen one is there again. Falls that one away three times in an hour, then it is left alone for two hours.
- **Over a wireless bridge:** an EAP245 that feeds a switch does not offer the mesh on, unless you tell it to: its page, *Overview*, **Pass the mesh on to other access points**.
- **Which antennas?** An EAP225 has two of 5 dBi for 5 GHz ([data sheet](https://static.tp-link.com/upload/product-overview/2026/202603/20260305/Datasheet_EAP225%204.20.pdf)), an EAP245 v3 three of 4 dBi ([data sheet](https://static.tp-link.com/upload/product-overview/2026/202606/20260618/Datasheet_EAP245%203.0%20-%20EG%20ONLY.pdf)). At the same distance the EAP245 is mostly the faster one; the place matters more than the model.

This works between these access points, a [Linksys MR8300](../mr8300/README.md) as parent, and UniFi's own. As far as possible: *Transmit Power* on **High** or **Auto**, *Channel* on **Auto**. For the 5 GHz *Channel Width*, see below.

### A fast mesh

1. In UniFi, open the access point that the others connect to (at a Linksys MR8300: its access point half) and set the 5 GHz *Channel Width* to **80 MHz**. That is about twice as fast as 40. Its Wi-Fi is away for a moment.
2. Look at **Mesh** on the page of this access point: the signal, how wide the channel is, and at what rate it sends and receives. Those rates are over the air; a bit more than half is left for data. So 360 Mbps gives at most about 200, and 867 Mbps about 500.
3. Weaker than about -70 dBm, for example through several walls? Then 40 MHz holds better. Moving one of the two a few metres, or away from metal, does more than any setting.

4. Compare with **Speed test**: *Only to your router* is the mesh alone, *Start* the mesh and the internet. Is the first much higher? Then the mesh is not the limit, but the router or the line: [what to look at](../mr8300/README.md#the-internet-is-slower-than-the-mesh).
5. Did the mesh fall away? *Overview*, **What happened**, says when, and why as far as the radio tells it.

### The best channel, by itself

An MR8300 offers its mesh on two radios: one for the channels 36 to 64, and one for 100 and up. A [wireless bridge](#wireless-bridge-for-a-switch) finds out which channel is the fastest, and the router goes to it. Nothing has to be set in UniFi for it.

1. Update both: the MR8300 to **1.0.19**, and this access point to **1.1.12**.
2. On the page of this access point: *Overview*, **Range**, *The mesh to your router*, **Find the best channel**. It takes three to ten minutes. Meanwhile the connection falls away some times, for up to half a minute.
3. The table shows what each channel did, down and up. The fastest is kept, on both sides. One that is hardly slower (10 percent) and has more power goes before it, because it reaches further.

- **It does this by itself too**, between 3 and 5 at night: once a week, or when the mesh is a quarter slower than when it was measured. The controller may be off then. *Not by itself at night* ends that.
- The router changes the radio that the mesh is **not** using, so the two never lose each other. When nobody confirms a channel within twelve minutes, the router goes back by itself.
- It also makes the channel 80 MHz wide, when UniFi has it narrower.
- The two talk to each other with the key of the mesh, which only your own devices have. Nobody else can change the channel this way.
- Channels 116 to 128 are left out: in Europe a radio must listen there for ten minutes first.
- **A channel has a reason instead of a speed?** That is what went wrong there, after a second try. Up to 1.1.16 it only said *Failed*, and that also happened to good channels: the access point could go to the other radio in the middle of a measurement.
- Does the kept channel fall away later, three times in an hour? Then it goes to the other radio by itself, and tries again after six hours.
- **Choose the channel yourself** (from 1.1.19): in the same place, choose 36, 52 or 100 and press **Use this channel**. Your router changes with it, and the table shows how fast it is there. It then stays on it, also after a restart, and nothing is measured at night. When the channel does not work, the mesh goes back. **Find the best channel** or **Take any channel** ends it. (There is no channel 54 at this width: that block is 52 to 64.)
- **You chose 52, and there is radar?** Your router must listen for radar on 52, and on 100 too. When it hears some, or thinks so, the law makes it leave at once and stay away for half an hour. From 1.1.23 on, the mesh then goes to the other radio of your
  router (100) within some seconds, if that is strong enough here. Meanwhile the first radio listens on 52 again without anybody noticing, and the mesh goes back at a quiet moment, or within two hours. Each of the two changes takes up to half a minute. Does the radar come back
  soon after, then it stays on 100 for one hour, two, four, and at most eight. To see it in the log of the router: `logread | grep RADAR`.
- Do you want the channels of UniFi? On the page of the **router**: *Overview*, **Range**, **Keep the channels of UniFi**.
- With an older router it compares the two channels of that moment. Before 1.1.12 this search could fail in Europe: it also asked for channel 144, which is not allowed there, and the radio then refused the whole search.

### The most speed for the mesh

A radio does one thing at a time. When phones and laptops use the same radio as the mesh, they share its time.

1. On the page of the MR8300: *Overview*, **Range**, *The mesh and your devices*, **Wi-Fi for devices**.
2. Choose, and press **Save**:
   - *Not on the 5 GHz radio of the mesh*: devices use 2.4 GHz and the other 5 GHz radio. This is the best choice for most.
   - *Off: only the mesh*: this router has no Wi-Fi for devices at all any more. Only when other access points cover the place.
3. The mesh stays on, whatever you choose. *On all radios* brings everything back.

**What can you expect?** This only helps while devices are busy on that radio. The radios of an MR8300 have two antennas for each band, so the link is 867 Mbps at best, and a bit more than half of it is left for data: about 400 to 500 Mbps close by, and 300 to 400 at a link of 650. A cable is the only way to be sure of more.

**Use 1.1.10 or newer for a [wireless bridge](#wireless-bridge-for-a-switch).** In older versions the 5 GHz radio could get the settings of the 2.4 GHz one after a restart, and then sent only 20 MHz wide.
And update an MR8300 to 1.0.17: before that, a VLAN could stay away, and before 1.0.16 it could send an access point away when some answers got lost on a full line.

The speed test on the access point itself shows less than the mesh can do, because its small processor has to make all the traffic (the page says so when that is the limit, and shows how busy the router was too). A computer on the cable behind it gives the true figure.

**Use 1.1.17 or newer for the most speed**, and 1.0.24 or newer on a Linksys MR8300. These access points have one processor core, which moves the data and does everything else. Older versions looked at the mesh with some 30 small programs every second, and sent a full report to UniFi every second while its page or app was open. Now it only looks at the link itself every second, the rest every half a minute or when something changes, and the reports take at most a tenth of the time. When the mesh falls away port 1 still takes over just as fast. For a test, close the UniFi page and app all the same.

From 1.1.15 on each packet itself costs less too:

- **No double check.** The Wi-Fi chip already proves that a frame arrived unchanged. For networks with a VLAN Linux added up every byte once more; now it does not.
- **The tags of the VLANs** are put right by the Wi-Fi driver, and no longer by rules that every packet had to pass.
- **[Fewer confirmations](fewer-acks/README.md).** During a fast download your computer sends thousands of small confirmations a second. Those that a later one makes needless are left out.

**Fast to the router, but not to the internet?** With a Linksys MR8300 as the router, first [let the router find the fastest way](../mr8300/README.md#let-the-router-find-the-fastest-way) (from 1.0.25). If that does not help, see [two steps](../mr8300/README.md#two-steps); on the one pair where it was measured, it did not make the internet faster. This access point needs no update for either.

**Lost packets.** A packet that gets lost in the air for good hardly slows a test to your router, but a download from the internet goes slower for a while after it. The speed test says how many got lost and where, and the choice of the best channel counts them. Two causes are gone since 1.1.17 (MR8300: 1.0.23):

- **Listening elsewhere.** UniFi wants to know which access points hear each other, so each one listens on another channel for a tenth of a second, once a minute, and every ten seconds in the first minutes after a start or an update. Whatever the other side sent meanwhile was lost. Now it does so only while next to nothing goes through that radio.
- **1.1.16 and 1.0.22 were slower.** They had a changed Wi-Fi driver and another division of the work over the router's cores, which cost the processors more than it gained. Both are gone again.

After an update, wait about five minutes before you test: the router then also reads its lists and settings again.

A speed test always fills something, so this processor can still show 100 %. What counts is how many Mbps it does by then.

**Still slow, and the busiest core is this device?** [This measurement](measure/README.md) shows what its processor is busy with.

### Range

*Overview* has a part **Range**: the country, what each radio sends, what the law allows there on that channel, and what the best channel allows. In Europe that is 23 dBm on channels 36 to 48 and 27 dBm on 100 to 140, which is two and a half times as much.

- **Use the strongest channel** goes to such a channel, also when UniFi asks for another one. The 5 GHz Wi-Fi is away for one to three minutes, because on those channels a radio must listen for radar first. The same button goes back to the channel of UniFi.
- On *Auto* in UniFi this access point leaves the channels with radar out by itself; the button includes them. An MR8300 uses them on *Auto* too.
- An access point that is connected to a mesh follows the channel of the other side. Change it there.
- The country is the one that is set in UniFi, so set the one where the access point is. More than the law of that country allows is not possible, on purpose. Some devices keep the region that the factory stored in them; then the figures are
  those of that region, whatever UniFi says ([more](../mr8300/README.md#problems)).
- **23 dBm here and 26 on the router, on the same channel?** On channels with radar (52 to 140) the software of the router tells everything that is connected to stay 3 dB under the limit ([hostapd](https://w1.fi/cgit/hostap/tree/src/ap/beacon.c), as a precaution for devices that do not control their power). In most of Europe those 3 dB are already off in [the limits that Linux has](https://git.kernel.org/pub/scm/linux/kernel/git/wens/wireless-regdb.git/tree/db.txt), so they were taken off twice. From 1.0.23 on the router says 0 there, and both send what the law allows. Elsewhere, as in the United States, it stays as it was.
- *At best* is the most on any channel, not what it sends now. In the United States that is 30 dBm, but only on channels 149 to 165.
- *Allowed* and *At best* show figures of another country (in Europe 30 dBm at best), after *Use TP-Link's radio data* or a change of the Wi-Fi driver? The radio then followed the rules of the United States. Update to 1.1.11 (MR8300: 1.0.18); the restart after the update puts it right.
- 100 and 104 are the same at 80 MHz: the radio uses 100 to 112 together, and the number says which one is the main channel.

### A device is slow on the Wi-Fi

Most often it is on 2.4 GHz. That reaches further, but is some five times slower than 5 GHz, and laptops like to stay on it. From 1.1.11 on (MR8300: 1.0.18) *Overview*, **Wi-Fi devices** shows for each device the band, the signal and the speed of the link.

1. **In UniFi:** the 5 GHz *Channel Width* of the access point on **80 MHz**, and *Band Steering* on, if your version of UniFi has it.
2. **On this page:** **Ask devices to use 5 GHz**. A device on 2.4 GHz with a good signal (-65 dBm or better) is asked to change, three times at most. Nothing is disconnected: a device that has only 2.4 GHz stays. On the MR8300 this is on already.
3. **On a Windows laptop that stays on 2.4 GHz:** *Device Manager*, *Network adapters*, the Wi-Fi adapter, *Properties*, *Advanced*, **Preferred Band**: **Prefer 5 GHz**. Is it not in the list? Install the Wi-Fi driver of the maker of the laptop.
4. **Still slow on 5 GHz?** A mesh on the same radio shares the air with the devices. An MR8300 has two 5 GHz radios, and asks devices to take the one without the mesh first.

### The Wi-Fi driver

From version 1.1.9 on there are two drivers for the radios in it: the one of OpenWrt 25.12.7, and a newer one of the same maker ([ath10k-ct](https://github.com/greearb/ath10k-ct), December 2026). The newer one repairs, among other things, a fault in which the connection between two access points gets out of step, loses nearly everything, and [does not recover by itself](https://github.com/greearb/ath10k-ct/commit/94f6c04).

**EAP245 v3: it sent 40 MHz wide only.** Many saw that this model [sends at half the speed at which it receives](https://forum.openwrt.org/t/tp-link-eap245-v3-stuck-at-40mhz-on-5g/96626), and it was [reported to OpenWrt](https://lists.openwrt.org/pipermail/openwrt-bugs/2020-October/000827.html) in 2020. The cause is in the driver. It gives the radio a list of allowed speeds, made for three antennas, but the radio reads it as one for four, and so finds no speed at all for 80 MHz. From 1.1.12 on the newer driver is repaired ([the change](../wifi-driver/patches/ath79/100-qca9982-80mhz.patch)). That was worked out from the code of the driver; it was not measured on a real EAP245 yet. Look at **Mesh** on *Overview*: "sends" should now be close to "receives". OpenWrt's own driver still has the fault, so use the newer one. The EAP225 and the MR8300 do not have it.

- At each start OpenWrt's driver starts first, and then the newer one takes over.
- From 1.1.20 (MR8300: 1.0.28) a radio starts again by itself after a frame that it could not make sense of. Before, it heard nothing any more until somebody switched the Wi-Fi off and on. And the mesh connects again after the firmware of a radio had stopped. Both come from newer Linux, and cost no speed: the rest of the driver is the same.
- OpenWrt's one comes back by itself when a radio is missing, when the radio keeps failing, when a start breaks off four times in a row, or when the mesh is there only with OpenWrt's one.
- The page shows which one runs, under **Firmware**, *Wi-Fi driver*, and has a button for the other. With SSH: `unifi driver`, `unifi driver old`, `unifi driver new`. A change takes the Wi-Fi away for about half a minute.

**EAP245 v3 only: TP-Link's radio data.** Each radio needs data about its board: how many antennas, how much power on which channel. OpenWrt has none for this model and uses that of another board. The button *Use TP-Link's radio data* downloads TP-Link's firmware from TP-Link's own server, checks it, and takes only that data out of it (it is not in this software). Compare with the speed test before and after; the same button takes it away again.

**It finds no mesh, while the parent is on?** Look at *Overview* on the page of this access point, at **Mesh**: it says what it does hear.
- *It hears the Wi-Fi of your router ..., but no mesh in it*: the router does not offer one. Update an MR8300 to **1.0.12** or newer: it then always offers its mesh when *Wireless Meshing* is on in UniFi, also if UniFi forgot to pass on *Mesh Parent*,
  and its page says at *Radios* if it is on the air.
- *It hears the mesh ..., and tries to connect*, and that stays so: does it say that it is refused? Then the two do not have the same key. Restart both.
- *It hears nothing*: too far, or 5 GHz is not there yet. On channels with radar the parent first has to listen, for one minute or ten after each start.

## Wireless bridge for a switch
For a switch with no good cable to the router. The access point broadcasts no Wi-Fi. It only receives, over the mesh, and gives **all VLANs** to the switch, also those without a Wi-Fi network.

```
router (mesh parent)  ))) 5 GHz (((  EAP245 port 2 ---- trunk port of the switch
router -- powerline ===== powerline -- PoE injector -- EAP245 port 1   (power + reserve)
```

1. Adopt it with a cable, and follow steps 1 to 4 of [Meshing](#meshing). It takes your router as its parent by itself; another one you choose at *Connect to* on its page.
2. Its page, *Settings*, **Wireless bridge for a switch**: *Turn on*. The Wi-Fi networks go off within a minute.
3. Take the powerline cable out of the switch and put it in the PoE injector (the *LAN* side). The *PoE* side goes to **port 1** (ETH1) of the access point.
4. Connect **port 2** (ETH2) to a port of the switch that lets all VLANs through: a trunk, native VLAN 1. In UniFi: *Native VLAN* Default, *Tagged VLAN Management* Allow All.

The page then shows, under *Overview*, which way the data goes, to which access point it is connected, how strong the signal is, what is on both ports, and what happened lately.

- **The mesh goes first**, also with the powerline in port 1. Port 1 only carries data while the mesh is gone, and never at the same time: that would be a loop.
- While the mesh works, the data side of port 1 **sleeps**: the light of the powerline adapter for that cable goes off. The power stays on.
- The mesh gone: port 1 wakes up and takes over in about 10 seconds. A powerline adapter that went to sleep itself can add to that. The mesh back: the access point waits until that is stable for 10 seconds, longer if it keeps falling away, and goes back by itself. It keeps looking for the mesh all the time, also after days.
- **Try port 1** on the page sends everything over port 1 for a minute and says whether the router answers there.
- Connected, but the router does not answer over the mesh for two minutes: the access point makes a new connection by itself, and port 1 carries the data meanwhile.
- The 5 GHz radio stays on while this is on, also when it is switched off in UniFi: nobody could reach the access point any more otherwise.
- Does the switch still have another cable to the router? Then the mesh waits, for that would be a loop as well. The page says so.
- **Other access points on that switch** work as with any cable: connect them to a trunk port of the switch (native VLAN 1), and they broadcast the Wi-Fi networks that UniFi gives them, on every VLAN. Switch *Meshing* off for them in UniFi, for they have a cable.
- **VLANs over the mesh** need version **1.1.7** here and **1.0.17** on an MR8300. The Wi-Fi chips of both lose the usual tag of a VLAN (802.1Q) without a word: only the default network came through. Now the tags are 802.1ad on the air, and as they were on the cable. With an access point of Ubiquiti as mesh parent the VLANs may still stay away; the default network always works.
- On a Catalyst by hand, the port to the access point: `switchport mode trunk`, and no `switchport trunk allowed vlan` line that leaves VLANs out.
- An access point with **one** socket (EAP225, EAP245 v1) can do it too, with PoE from the switch or an injector, but without a reserve.
- By SSH: `unifi bridge`, `unifi bridge on`, `unifi bridge off`, `unifi bridge try`. Turning it off brings the Wi-Fi networks back. After that both sockets are joined again, so take one of the two cables out first.

> Tested on a virtual EAP245 v3 with this software, simulated radios, a virtual [MR8300](../mr8300/README.md) as router and a real UniFi Network: three VLANs at once, one of them without Wi-Fi, a pretend access point with clients in two VLANs behind the switch, the mesh falling away
> and coming back, a second cable, a restart. On a real EAP245 v3 with a real MR8300 and a Catalyst behind it: the mesh, the VLANs over it, and port 1 as the reserve. The distance is up to your house: use *Try port 1* once, and take the mesh parent off its power once, before you rely on it.

## WiFiman

The WiFiman app, and other programs that look for UniFi devices, see it under its UniFi name from version 1.1.3 on. Before, WiFiman went by the maker of the MAC address and called it a TP-Link.

## The light

As a UniFi access point, with orange for its white and green for its blue:

| | |
| --- | --- |
| orange, flashing each half second | starting; or, once adopted, waiting for UniFi, at most three minutes (then it shows its normal light, also without UniFi) |
| orange | started, ready to be adopted |
| green | adopted and running |
| green, off for a moment every 5 seconds | no cable and no mesh link |
| green, flashing fast | *Locate* |
| orange and green in turn | *Update* in UniFi |
| off | turned off in UniFi |

Orange flashing so fast that you cannot count it is OpenWrt's rescue mode (the button was pressed during the start): restart without touching it.

The first seconds after power on belong to TP-Link's boot program and can be green.

## No address?

The access point asks for an address on the cable (DHCP). As long as nothing answers, it is at **192.168.1.20** after some 45 seconds, as a UniFi
access point: give a computer 192.168.1.100, mask 255.255.255.0, on the same cable or the second socket, and open `http://192.168.1.20`.

## Updates

By themselves. When there is a new version here, the access point's web page says so, and UniFi shows its *Update* button. Press either one: the access point
downloads the new version from this repository, checks it and installs it. The Wi-Fi is gone for about four minutes; password, adoption and settings stay.

On the page, *Settings*, you choose: tell me (how it starts), install by itself at night, or no updates: then nothing is looked for or installed, also not when
UniFi asks. *Firmware* shows the newest version and has the buttons. UniFi's dialog names a version of Ubiquiti; what is
installed is always the one from here. Does UniFi offer a version of Ubiquiti while there is nothing new here? Then the access point says that it has it, and changes nothing. [How it works, and what it sends](../UPDATES.md).

### Update by hand

For an access point without internet, with *No updates*, or with an image from before *Software updates*:

1. Download the file for your version, by pressing its name. It is always the newest.

   | | |
   | --- | --- |
   | EAP245 **v3** | [`eap245v3-update.bin`][eap245v3-update.bin] |
   | EAP245 **v1** | [`eap245v1-update.bin`][eap245v1-update.bin] |
   | EAP225 | [in its own guide](../eap225/README.md#update-by-hand) |

2. Open `http://<address of the access point>`, sign in, and go to *Firmware*, *Install a file*. Choose the file that you downloaded.
3. The page says what it is, and refuses a file for another model or a damaged one. Leave *Keep the settings and stay adopted in UniFi* on, and press **Update**.
4. Wait four minutes and do not cut the power. The adoption, the password and the settings stay. *Firmware* then shows the new version.

Can the page not do it, because the image is so old that it has none? By SSH:

    scp -O eap245v3-update.bin root@<address>:/tmp/
    ssh root@<address>
    echo /etc/unifi-openwrt/ >> /etc/sysupgrade.conf      # keeps the adoption
    sysupgrade /tmp/eap245v3-update.bin

### The *Update* button of UniFi does nothing?

Up to version 1.1.2 the update could stop because the access point had too little free memory (it has 128 MB). Then the light flashed, and the old version came back. An old version cannot repair that itself, so once:

1. Restart the access point, so that its memory is empty, and wait two minutes.
2. Open its web page, *Firmware*, and press **Update** at once. The page also says why when it does not work.
3. Still not? Install the file by hand, [as above](#update-by-hand).

From 1.1.3 on it makes room by itself, and tries again after one, five and fifteen minutes.

## Back to TP-Link's firmware

**One button.** On the access point's web page: *Firmware*, *Back to TP-Link's firmware*, **Restore TP-Link's firmware**. The access point downloads the right file for
its model from TP-Link's own server, checks it, and installs it. Wait six minutes and do not cut the power. Then:

- TP-Link's page is back at the access point's address. Does it not take your password? Hold the reset button for some 10 seconds: on a v1, and on the EAP225,
  TP-Link's old settings are still there.
- Remove the access point in UniFi. Do you want TP-Link's newest firmware? Install it now on TP-Link's page, *System, Firmware Update*.

There is no report of this from a real access point yet: the download, the check and the conversion were, with TP-Link's real files, and the writing of the flash was not.

**Without internet**, do the same with a file that you download yourself. TP-Link encrypts its newest firmware, and only TP-Link's own firmware can read
that. So you go back with the last version that is **not** encrypted (the button does the same), and update from there on TP-Link's page:

| | first this one | after that, on TP-Link's page |
| --- | --- | --- |
| EAP245 **v3** | [5.3.2](https://support.omadanetworks.com/en/download/firmware/eap245/v3/) | 5.3.3 or newer |
| EAP245 **v1** | [1.4.0](https://support.omadanetworks.com/en/download/firmware/eap245/v1/) | |
| EAP225 **v3** | [5.2.2](https://support.omadanetworks.com/en/download/firmware/eap225/v3/) | 5.2.3 or newer |
| EAP225 **v4** | [5.2.2](https://support.omadanetworks.com/en/download/firmware/eap225/v4/) | 5.2.3 or newer |

1. Download that version, for exactly your hardware version (see the label). The zip file is fine as it is.
2. On the access point's web page: *Firmware*, *Install a file*, choose it. The page says what it is, and refuses a file for another model, a damaged one, or
   an encrypted one. Press **Update**, and go on as after the button above.

OpenWrt describes the same way, with the file converted by hand, for the
[EAP245 v3](https://openwrt.org/toh/tp-link/eap245_v3), and [others](https://forum.openwrt.org/t/tp-link-eap225-back-to-original-firmware/129626) did it on an EAP225.

**Can the web page not be reached?** The EAP245 **v3** has a [recovery mode](https://support.omadanetworks.com/en/document/13072/) of TP-Link that works
before the image starts: give a computer the address 192.168.1.100, mask 255.255.255.0, connect it by cable, hold the reset button while you connect the
power, and open `http://192.168.1.1`. Older ones ask for the file by TFTP instead:
[Tftpd64](https://pjo2.github.io/tftpd64/) on that same computer, the firmware renamed to `EAP245v3_up.bin`. The others do not have it; use
the rescue mode below, and then the web page.

## It starts, but cannot be reached

OpenWrt's rescue mode works also when the settings are wrong. A computer with address 192.168.1.100, mask 255.255.255.0, on the same cable. Power on;
as soon as the light flashes orange, press the button briefly, several times, until it flashes very fast (not earlier: with the button held at power on,
TP-Link's recovery starts instead). Then, with the file for your version ([v3][eap245v3-update.bin], [v1][eap245v1-update.bin]):

    ssh-keygen -R 192.168.1.1
    scp -O eap245v3-update.bin root@192.168.1.1:/tmp/
    ssh root@192.168.1.1
    sysupgrade -n /tmp/eap245v3-update.bin

## Build

The newer Wi-Fi driver is made by [`wifi-driver/build.sh`](../wifi-driver/build.sh); its result is in the repository.

`./build.sh` makes the images, and `../release.sh` a new version for everybody ([how](../UPDATES.md#making-a-new-version)). The program on the access point is unifi-openwrt with
[`unifi-openwrt.patch`](unifi-openwrt.patch); in a copy with that patch, `go test ./...` runs its tests. What is in the images, and its source: [SOURCES.md](../SOURCES.md).

[eap245v3-install.bin]: https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/dist/eap245/eap245v3-install.bin
[eap245v3-update.bin]: https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/dist/eap245/eap245v3-update.bin
[eap245v1-install.bin]: https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/dist/eap245/eap245v1-install.bin
[eap245v1-update.bin]: https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/dist/eap245/eap245v1-update.bin
