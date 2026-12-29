# Project UniFied: Linksys MR8300 as a UniFi gateway and access point

An image that turns a Linksys MR8300 into **two UniFi devices in one box**:

| In UniFi | What it is | Why this one |
| --- | --- | --- |
| **Gateway Max** | the five network ports and the routing | the UniFi gateway with the same ports: one for the internet, four for your network, and each of those four gets its own VLANs |
| **Access Point XG** (some lists say *UAP XG*) | the Wi-Fi | the UniFi Wi-Fi 5 access point with the same three radios: one on 2.4 GHz, two on 5 GHz |

Everything runs on the router itself: OpenWrt 25.12.7, [unifi-openwrt](https://github.com/antoniocosta/unifi-openwrt) (GPL-2.0-or-later) for the Wi-Fi, and the gateway of this project.
No software of Ubiquiti or Linksys is in it.

> **Status: in use on one real MR8300**, in a home network with a real controller: installing (from Linksys's firmware 1.1.10.210186), its web page, both halves adopted, internet, VLANs, Wi-Fi, updates without a restart,
> and an [EAP245](../eap245/README.md) that meshes to it with all VLANs. **Only tested in a simulation:** the self-test, messages when the internet is gone, choosing it as mesh parent in UniFi, WireGuard, forgetting, and going back; that was a virtual
> router with five ports and three simulated radios, against a real UniFi Network 10.6. Not known yet: an access point of Ubiquiti that meshes to it, and the lights.
> **Keep your present gateway** until this one has worked for some days, and tell how it went in an issue.

**What you do, in short:** [A. install it at your desk](#a-install) → [B. test it, nothing changes in your network](#b-test-it-first) → [C. let it take over](#c-take-over-from-your-gateway), some seconds
without internet → [D. adopt it](#d-adopt). [Going back](#back-to-your-old-gateway) is putting two cables back.

The ports at the back, from left to right: *Ethernet* **1, 2, 3, 4** (blue) are LAN 1 to LAN 4, and the yellow one is **Internet**.

## A. Install

At your desk, with a computer on a cable. Your network does not notice anything.

1. **Download** [`mr8300-install.bin`][mr8300-install.bin].
2. Put the cable of the computer in port **1** of the MR8300, **nothing in the Internet port**, and open `http://192.168.1.1`. Sign in, or go through Linksys's setup first.
   (Has your home network addresses of 192.168.1.x too? Turn the Wi-Fi of the computer off for a while.)
3. Open **`https://192.168.1.1/fwupdate.html`** (type `https://`; the browser warns about the certificate: go on, it is your own router). If it asks, sign in with **admin** and the password of the router.
   Choose the file, and start the update. It says that it does not know the name of the file: go on.
   The usual page, *Connectivity, Basic*, has no manual update in newer versions of Linksys's firmware: it only offers *Automatic* and *Check for Updates*. [Does the address not open?](#problems)
4. **Leave it alone for ten minutes.** It restarts twice. In between, `http://192.168.1.1` tells what it is doing. When the light is steady amber it is ready.
5. Open **`http://192.168.77.1`**, and sign in with **admin** / **admin**. It asks for a password of your own at once. (No page? Take the cable out of the computer and put it back.)

Never install [`mr8300-update.bin`][mr8300-update.bin] or another recent OpenWrt from Linksys's page: its boot program reads too little of it, and the router would not start. The installer sets that right first.

Does it have OpenWrt already? Then install the same file by SSH: `sysupgrade -n -F /tmp/mr8300-install.bin`.

## B. Test it first

Without adopting anything, and without changing anything in your network. The MR8300 is then an ordinary device behind your present gateway.

1. Put a cable from your network (a switch, or a free LAN port of your gateway) into the yellow **Internet** port of the MR8300.
2. Put a computer in port **1**, open `http://192.168.77.1`, and go to **Test it**. Press **Start**.
3. It makes two test Wi-Fi networks and a test VLAN, and shows a list with what works. Try these three; the lines turn green by themselves:

| Try | What must happen |
| --- | --- |
| a computer in each of the ports 1, 2 and 3 | it gets an address 192.168.77.x, and the internet works |
| the computer in port **4** | it gets an address 192.168.**78**.x: that port is in another VLAN |
| your phone on `MR8300-test`, then on `MR8300-test-VLAN` (the password is on the page) | the first gives 192.168.77.x, the second 192.168.78.x; internet on both |

4. Press **Listen for Wi-Fi**: every radio must hear networks in the neighbourhood.
5. All green? **Stop the test.**

- **5 GHz is not there at once.** On many channels the law wants the router to listen for radar first. That takes a minute, on a few channels ten.
- **Your own network uses 192.168.77.x**, or the page says *The internet side has the same network*? Choose another *Address of this router* under **Settings, Start settings**, for example 10.77.0.1/24.
- **UniFi already shows a Gateway Max and an Access Point XG**, ready to adopt. That is right: it found your controller. **Do not adopt them yet.** UniFi has one gateway per site, and that is still your old one.
- **Do you also want to see it adopted before you take over?** That works in a *separate site*, and your own site stays as it is:
  1. Make a new site in UniFi. In that site, give the network *Default* an address that your own network does not use, for example `10.88.0.1/24`.
  2. Adopt the Gateway Max and the Access Point XG there. (They are not in the list? Fill in the address of the controller on the page of the MR8300, under **Settings**.) After a few minutes the MR8300 is on the
     new address, `http://10.88.0.1`, and you can try VLANs, ports and Wi-Fi.
  3. When you have seen enough: remove both in that site, and press **Back to the start settings** under **Take over**.

## C. Take over from your gateway

The MR8300 reads the settings of your present gateway from your UniFi controller, shows them, and uses them. It works from the moment that the cables are in, also without UniFi. For a USG, and
for every other gateway that UniFi manages.

**Before**, while your network just goes on:

1. Leave it connected as in the test: its **Internet** port to your network.
2. On its page, **Take over**: fill in the address of your controller, and the name and password of an administrator (a *local* account, not the one of ui.com; the password is used once and not kept). Press **Read the settings**.
   This works with UniFi Network on a computer, UniFi OS Server and UniFi consoles; the router finds out which one it is.
3. **Look through the list.** It shows what it takes over: the internet connection, networks and VLANs, DHCP with fixed addresses, port forwards, routes, firewall rules, local names, and what goes on which port.
   Under it stands what comes from UniFi only after the adoption, and what this router cannot do. PPPoE? If it could not read the password of your provider, it asks for it.
4. Press **Get ready**. Nothing changes yet.

**The moment itself**, some seconds to a minute without internet:

5. Pull the cable out of the **Internet** port of the MR8300. That is the sign: it takes the settings, and the addresses, of your old gateway.
6. Take the cable of your **modem** out of the old gateway, and put it in the **Internet** port.
7. Take the cable of your **network** (the switch) out of the old gateway, and put it in port **1**. All VLANs are on that port, as on the LAN port of a USG.
8. Open its page at the address that your gateway always had, for example `http://192.168.1.1`. *Take over* now shows whether the internet works.

Your switches, access points and Wi-Fi go on during all of this: only the way to the internet, and between your networks, is gone for a moment. Existing calls and downloads stop. The MR8300 also takes the
MAC address of the old gateway on the internet side, because many modems only talk to the device that they know.

**No internet after two minutes?** Take the power off the modem for ten seconds. Still nothing? Put both cables back in the old gateway: your network is as it was.

Leave the old gateway in its place, **without cables**, until you are satisfied.

## D. Adopt

Take your time; the network already runs.

1. In UniFi, *UniFi Devices*: choose the old gateway, and **Remove** (or *Forget*) it. Your networks, firewall rules and port forwards stay: they belong to the site.
2. Press **Adopt** at the **Gateway Max**, and wait until it is *Online*. UniFi now sends its settings, also the firewall policies that the router could not read itself. If nothing differs, you notice nothing.
3. Press **Adopt** at the **Access Point XG**. Your Wi-Fi networks come from UniFi.

The light turns blue. If settings from UniFi cut the router off from the controller, it takes them back by itself, says so on its page, and tries them again after ten minutes and after an hour.

**Did you use the second LAN port of a USG (LAN 2)?** Then put the cable that was in it in port **2** of this router, and the cable of the USG's LAN 1 in port **1**. A Gateway Max has no second LAN port, and
UniFi leaves the networks of that port out of its settings without saying so. This router keeps them working as they were on the USG: they are marked *kept* on its page *Networks*, where you can also remove them.
What you change about these networks in UniFi has no effect on the router.

**Is your UniFi server off at night?** No problem; see [When the UniFi server is off](../README.md#when-the-unifi-server-is-off).

**Did you adopt it before you moved the cables?** That is fine. It waits, UniFi shows *Getting Ready*, and as soon as you do part C the settings from UniFi come into use.

**Meshing:** other UniFi access points can mesh to this one, on both 5 GHz radios, with all your VLANs. The MR8300 itself does not mesh to others.

1. In UniFi, *Settings, WiFi*: **Wireless Meshing** on.
2. That is enough for the router: from 1.0.8 on it offers its mesh then, whatever *Mesh Parent* says. *Overview* on its page shows it under *Radios*, with the access points that are connected.
   To have UniFi offer it in the list of step 4: *UniFi Devices*, **Access Point XG**, *Settings*, **Mesh Parent** on. Is it on already? Then turn it off, *Apply Changes*, turn it on, *Apply Changes*, once: UniFi can show it as on without ever having written it down.
3. Wait some ten minutes. UniFi only offers a parent that has *heard* the other access point, so the Access Point XG listens around by itself. With clients on its Wi-Fi it does that one channel at a time, which takes longer, and not while the Wi-Fi is busy.
4. Click the other access point, *Settings*, and choose the Access Point XG as its uplink. Without a choice it picks a parent itself.

**As far as possible:** in UniFi, Access Point XG, *Settings*, put *Transmit Power* on **High** or **Auto** for each radio, and *Channel* on **Auto**. The router then sends as strong as the law of your country allows, and on *Auto* it takes the
5 GHz channels where that is the most. In most of Europe these are 100 to 140, with 27 dBm; 36 to 48 have 23 dBm, and 149 and up only 14. After a start such a channel first has to listen for radar, for one minute or ten.
The name of the mesh is visible, as a network `vwire-` with a row of letters and digits. UniFi hides it, but a hidden one is only found by asking, which is not allowed on those channels. Nobody can join it without the key, which UniFi made and only your access points have.
A narrower channel (40 MHz in place of 80) reaches a little further and is half as fast. For a [fast mesh](../eap245/README.md#a-fast-mesh), choose **80 MHz** at the 5 GHz *Channel Width*. From 1.0.19 on, an access point on the mesh [measures the channels](../eap245/README.md#the-best-channel-by-itself) and the router takes the fastest. *Overview*, **Range** on the page shows what is allowed and has a button for the strongest channel ([more](../eap245/README.md#range)). More power than the law allows is not possible, on purpose.

**The WiFiman app** and other programs that look for UniFi devices get the answer *Gateway Max*, from 1.0.4 on. Before, WiFiman went by the maker of the MAC address and called it a Belkin router.

**Is the internet gone?** UniFi writes it in its *System Log*: *Internet Down* after some two minutes, *Internet Restored*, and how often it happened. The router notices it when the cable is out, when there is no address, and
when nothing on the internet answers any more. UniFi can also send it to you: choose that in its notification settings.

**VLAN per port:** *UniFi Devices, Gateway Max, Ports*: choose a port, then *Native VLAN* and *Tagged VLAN Management*. The page of the router, *Ports*, shows what each port has.

## Back to your old gateway

- **Before the adoption:** put both cables back in the old gateway. That is all. On the MR8300, *Take over*, **Back to the start settings**.
- **After the adoption:** put both cables back, remove the Gateway Max and the Access Point XG in UniFi, and adopt the old gateway again. It has the settings from UniFi within some minutes. If UniFi says that
  it is managed by another one, hold its reset button for ten seconds first.

## The web page

`http://<address of the router>`, user **admin** and your password; after the adoption the device login of UniFi (*Device SSH Authentication*) too.

| | |
| --- | --- |
| Overview | internet, both halves in UniFi, Wi-Fi, clients |
| Ports | each port: link, speed, its own network and the VLANs on it |
| Networks | networks, addresses, DHCP, and the devices in them |
| Ad blocking | lists, your own rules, and in which networks: [below](#ad-blocking) |
| Test it, Take over | parts B and C of this guide |
| Speed test | download, upload and delay of the router itself, live ([more](../README.md#speed-test)) |
| Firmware | [new versions](#updates), [installing a file by hand](#update-by-hand), [back to Linksys](#back-to-linksyss-firmware) |
| Settings | the controller (found by itself, or an address of your choice), start settings, updates, password, restart, back to the first settings |
| Log | what it is doing |

By SSH (`ssh root@<address>`, same password): `unifi status`, `gateway status`, `unifi log`, `unifi <address of the controller>`, `unifi auto`.

## Ad blocking

From 1.0.8 on, on the page of the router: **Ad blocking**. It is off until you switch it on, and UniFi has nothing to do with it.

1. Switch on the **networks** where you want no ads. The router then fetches the lists by itself, within a minute.
2. Is something blocked that you need? *What was asked lately* shows it: press **Allow** beside it. It can also show only what was let through, and only one device.

Everything is on that one page:

- **Lists**: each on or off, for all networks or only for some (*Change*). Add one of the known lists, or any other by its address. The router looks for a new version of each list every day, or at once with the button. If the internet or
  the server of a list is away, the last version stays in use, also after a restart.
- **Your own rules**: *Block* or *Allow* a name, or write them yourself. They go before all lists.
- **Devices that are left alone**, *Pause for 30 minutes*, and *What happens with it?* for a name.

There from the start are the [AdGuard DNS filter](https://github.com/AdguardTeam/AdguardSDNSFilter) and [Prime Video filtering](https://github.com/ajstrick81/Prime-Video-Filtering). They are not in this project: the router fetches them from their
makers. The Prime Video list has its version in its name; the router asks GitHub if there is a newer one, and changes to that.
It reads rules for AdGuard Home (with exceptions, `*` and regular expressions), hosts files, and plain lists of names.

- **What it cannot do:** it blocks names, not parts of a page or a video. Ads from the same address as the video stay, as on YouTube and in [Prime Video](#the-ads-in-prime-video).
- **Prime Video must keep playing** is on from the start: what Prime Video needs to start an episode (`atv-ps-eu.amazon.com` in Europe) and to get the video is never blocked, whatever a list says. Your own rules still go before it.
  To block only later in the video is not possible: the video comes in pieces, from the same servers, all the time.
- **Devices with their own DNS server**, such as many televisions, are caught as well, unless you switch that off. A device with a VPN, iCloud Private Relay or encrypted DNS goes around it; the list *HaGeZi: no DNS around it* closes most of those ways.
- **Your internet does not depend on it:** when the ad blocker stops, all questions go straight to the ordinary DNS server of the router again.
- What was asked is only kept in memory, and does not leave the router.

> Tested on a virtual MR8300 with the real lists: on and off for each network, a guest network too, a list for one network only, devices with another DNS server, own rules, a server that is away, and the ad blocker crashing or
> hanging. It took 17 MB of memory. On a real TV box in Europe Prime Video plays with it, and its ads stay.

### The ads in Prime Video

The router blocks the ad servers that the app asks for (names such as `ters-sgai1.eu-central-1.aiv-delivery.net`), and the ads come all the same. Amazon sends them [through the same servers as the episode](https://www.ghostery.com/blog/how-to-block-ads-on-amazon-prime),
and a router only sees names, not what is in the video. [Other makers of lists](https://github.com/darthvader666uk/blocklists) count 0 percent for Prime Video too. The maker of the Prime Video list, an experiment for America, [writes](https://github.com/ajstrick81/Prime-Video-Filtering)
that the harder you block, the more ads the app shows.

What you can try, in this order:

1. Switch the list **Prime Video filtering** off for a day. Are the breaks shorter? Then leave it off.
2. At *What was asked lately*, choose *Only what was let through*, and type the name of the TV box. Play an episode, and look which names come up when an ad starts. Press **Block** for one of them, and start the episode again. Does nothing play any more? Press **Allow**.
   Is there no new name when an ad starts? Then it came with the video, and no router can take it out.
3. Amazon has an option [without ads](https://advertising.amazon.com/library/news/prime-video-advertising-2026), for a fee. That is the only sure way.

## What to expect

**Comes from UniFi and works**, tried in the simulation: networks and VLANs, VLANs per port, DHCP with fixed addresses, local DNS names, port forwards, static routes, firewall rules and groups, guest and isolated networks,
blocking devices, Wi-Fi with WPA2/WPA3, hidden, guest and on a VLAN, channels, power, statistics and clients.

**Tried with real traffic in a simulation:** the WireGuard server, with UniFi's *Pre-Shared Key*: with the key the tunnel works, and without it the router does not answer.

**Made and accepted by the programs that must run it, but not tried with real traffic:** PPPoE, a VLAN or a fixed address on the internet side, IPv6, UPnP, dynamic DNS, smart queues, OpenVPN, L2TP, IPsec, and Wi-Fi with a login per person (WPA2 Enterprise).

**Does not work:** intrusion detection (IDS/IPS: too heavy for this hardware), a second internet connection, a guest portal, the names of apps in the traffic statistics, `config.gateway.json`, WPA3 Enterprise, the
debug terminal, and the USB port. UniFi may show these anyway, because a real Gateway Max has them.

- **It cannot run the controller itself** (UniFi OS or UniFi Network). It has a 32-bit processor, 512 MB of memory and 256 MB of storage; UniFi OS Server wants a 64-bit one and 20 GB of storage. Keep the controller
  where it is, or on a small computer. The MR8300 goes on when that is off.
- **It is a router of 2019.** Expect less than the 2.5 Gbps that UniFi shows for a Gateway Max: the ports are 1 Gbps. How fast it is with a firewall and VLANs is not measured on a real one.
- **Networks can reach each other**, as is normal in UniFi, unless you isolate them or make firewall rules. Between taking over and adopting, only the older kind of firewall rules is used, not the newer *zones*.
- **UniFi's *Update* button** at the Access Point XG updates both halves: it is one box. At the Gateway Max it does the same.
- **It works without the controller**, also after a power cut: it keeps the last settings.

## A safer WireGuard

The WireGuard server runs on this router, and you set it up in UniFi as always. Its encryption has not been broken. An extra key for each device also protects what is sent today against the computers of the future:

1. In UniFi, *Settings, VPN, VPN Server*, your WireGuard server: open the client, turn on **Pre-Shared Key**, press *Generate*, and save.
2. Load the new configuration or scan the new QR code on that device, and remove the old one there: without the key it does not connect any more.
3. Give every device a client of its own, remove those that you do not use, and never send a configuration or QR code by mail or chat: it is a key to your network.

## The light

| | |
| --- | --- |
| amber, flashing | starting; or, once adopted, waiting for UniFi, at most three minutes (then it shows its normal light, also without UniFi) |
| amber | ready, waiting to be adopted |
| blue | adopted and running |
| blue, flashing fast | *Locate* |
| amber and blue in turn, or together | a new version is being written: do not unplug it |
| red, flashing fast | *Reset* was held long enough: let go. While starting: OpenWrt's rescue mode, restart it without touching a button |

## Updates

By themselves. When there is a new version here, the page of the router says so, and UniFi shows its *Update* button at the Access Point XG. Press either one. **Internet and Wi-Fi stay on** from version 1.0.5 on:
only the programs of this project are replaced, which takes about a minute, and routing, Wi-Fi, DHCP and VPN are other programs. Does the new version not start well? Then the former one comes back by itself, and the page says so.
Only when OpenWrt itself changes, which is rare, the router restarts, and then internet and Wi-Fi are gone for about four minutes; the page says beforehand which of the two it is. Password, adoption and settings stay.

**From 1.0.4** the *Update* button still restarts the router, once. You can avoid that: `ssh root@192.168.1.1` (the address and the password of its page), and there, in one line:

    mkdir -p /tmp/live && cd /tmp/live && wget -qO- https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/dist/mr8300/mr8300-live.tgz | tar -xz && sh live.sh

It says `version … runs` after about half a minute. A version older than 1.0.4 refuses it, and changes nothing: use *Update* there.

 Does UniFi offer a version of Ubiquiti, while there is nothing new here? Then the router says that it has it, and changes nothing. On the page, *Settings*, you choose: tell me (how it starts), install by itself at night, or no updates. [How it works, and what it sends](../UPDATES.md).

### Update by hand

Without internet on the router, or when you turned updates off. This one is the whole image, so the router restarts:

1. **Download** [`mr8300-update.bin`][mr8300-update.bin].
2. On the page of the router: **Firmware**, *Install a file*, choose the file. The router checks it, and shows what it is.
3. Leave *Keep the settings* on, and press **Update**. Internet and Wi-Fi are gone for about four minutes; the page comes back by itself.

Not [`mr8300-install.bin`][mr8300-install.bin]: that one is only for the first time, and would erase everything.

## The Wi-Fi driver

From version 1.0.15 on there is a newer driver for the radios in it, beside the one of OpenWrt. What it repairs, and how the former one comes back by itself: [here](../eap245/README.md#the-wi-fi-driver).

**After an update without a restart it is not in use yet**, because the change takes the Wi-Fi away for about half a minute. Internet by cable goes on. Do it when it suits: on the page, **Firmware**, *Wi-Fi driver*, **Use the newer driver**. Otherwise it takes over at the next start.

## Back to Linksys's firmware

1. Remove both devices in UniFi, and take the router out of your network.
2. Download the firmware for the MR8300 [from Linksys](https://support.linksys.com/kb/article/583-en/) (an `.img` file). It is not in this repository.
3. On the page of the router: **Firmware**, *Install a file*, choose that file, and press the button. After five minutes it is an ordinary Linksys again, at `http://192.168.1.1`.

## Problems

- **A website or an app stopped working after you switched on ad blocking.** On the page, *Ad blocking*, *Pause for 30 minutes*. Does it work then? *What was asked lately* shows what was blocked: press *Allow* there.
- **`/fwupdate.html` does not open.** Try it with `http://` in front. Or sign in on Linksys's usual page, scroll to the very bottom, and click on the small link **CA**. *Connectivity* then has a **Choose File**
  button too. A router that has never been set up can answer on `https://192.168.1.1:52000/fwupdate.html`.
- **Linksys's page does not accept the file.** Nothing has changed on the router. Try once more with another browser, and with the file under its own name. Still not? Then go by way of OpenWrt's own, smaller file:
  1. Install [OpenWrt 22.03.7 for the MR8300](https://downloads.openwrt.org/releases/22.03.7/targets/ipq40xx/generic/openwrt-22.03.7-ipq40xx-generic-linksys_mr8300-squashfs-factory.bin) on the same page. **Not a newer
     version:** that would not start. Wait five minutes.
  2. In the folder with the file of this project, on your computer (there is no password yet):

         scp -O mr8300-install.bin root@192.168.1.1:/tmp/
         ssh root@192.168.1.1 sysupgrade -n -F /tmp/mr8300-install.bin

  3. Go on with step 4 of the installation.
- **`http://192.168.1.1` says *Stopped, and nothing more is written*.** The sentence after it says why. It is a small OpenWrt now, and safe. Restart it to try again.
- **It says *the router started this installer again*.** The real system was written, but did not start, and the router went back by itself: it has two places for a system. With `ssh root@192.168.1.1` (no password) you
  can try again: `rm /etc/mr8300-tried`, then `reboot`. The same again? `fw_printenv kernsize` must say `500000`; put what `logread` says in an issue.
- **It does not start any more after an update.** Turn it off and on some times, each time off again after about ten seconds. After some failed starts Linksys's boot program takes the system in the other place.
- **You forgot the password, or cannot reach it.** With the router on, hold *Reset* at the back with a paper clip until the light flashes red, some five seconds, and let go. Everything is as after the installation: `http://192.168.77.1`, admin / admin.
- **UniFi does not show it.** Is the controller in another network than the router looks in? Fill in its address: *Settings*, or `unifi <address>`.
- **UniFi says *Adoption failed* at the Gateway Max.** Is the old gateway still in that site? Remove it first.
- **UniFi keeps saying *Getting Ready* at the Gateway Max, while everything works.** The router does not use the settings from UniFi, and its page says why, in red:
  - *...not in use yet: ... still behind another gateway*: the Internet port is still in your old network. Do part C, the cables. It goes on by itself; or press **It has its place now**.
  - *...the controller could not be reached any more, so the former settings are back*: version 1.0.0 and 1.0.1 said this when the cables were not moved yet, and never tried again.
    [Update](#update-by-hand), do part C, and press **Try them again**.
- **UniFi says that the Access Point XG is *not broadcasting* a Wi-Fi network that is on.** Update to 1.0.2 or newer. Older versions turned a network off when you renamed one or added one before it, and all of them when the
  controller was away for a moment. After the update they come back by themselves. A 5 GHz network can take one to ten minutes after a start: on many channels the law wants the radio to listen for radar first.
- **UniFi does not offer the Access Point XG as a mesh parent, or an access point meshes to another one.** Update to 1.0.4 or newer, and follow *Meshing* in [part D](#d-adopt), also the step that turns *Mesh Parent* off and on.
  Does an access point stay with its old parent? Restart it: it looks for a parent when it starts.
- **An access point finds no mesh any more, while it worked before.** Update to **1.0.12** or newer. Versions 1.0.6 to 1.0.11 stopped offering the mesh as soon as an access point had connected to it, and looked for a mesh themselves. Older versions hid the name of the mesh (up to 1.0.6 on every channel, 1.0.7 on some), and offered none when UniFi had not passed on *Mesh Parent*.
  If the mesh falls off the air, the router starts that radio again by itself, within two minutes.
- **Over the mesh only the default network works, not the other VLANs.** Update this router to **1.0.17**, and the access point (EAP245, EAP225) to **1.1.7** or newer. Both are needed.
- **Over the mesh one VLAN does not work, the others do.** Update this router to **1.0.17**. Before that it left out a VLAN whose number is also in the name of the Wi-Fi link, such as VLAN 2 with `phy2-ap1`: devices in that network behind the access point went offline. The access point needs no update for this.
- **The page shows another channel than UniFi, such as 104 for 100.** At 80 MHz the radio uses 100, 104, 108 and 112 together; the number only says which of the four is the main one. The router can change that by itself, to agree with a neighbour, and
  it makes no difference in speed. Is it a channel from another group? Then an access point on the mesh found it to be faster, or *Use the strongest channel* is on. Both are in *Overview*, **Range**; *Keep the channels of UniFi* ends the first.
- ***Range* names the country of UniFi, but the figures are those of another one.** The factory stores a region in the radios, and that can go before the country of UniFi. One router here kept to European
  channels and power with *United States* in UniFi. This software does not change that. Use one that was sold in your own country, and set that country in UniFi. What the radios go by: `iw reg get`, by SSH.
- **A device on the Wi-Fi of the router is slow, while the mesh is fast.** Look at *Overview*, **Wi-Fi devices**: is it on 2.4 GHz? From **1.0.18** on the router asks such devices to come to 5 GHz. [What else helps](../eap245/README.md#a-device-is-slow-on-the-wi-fi).
- ***Range* says that a radio *follows the rules of another country now*.** Restart the router. Up to 1.0.17 this could happen after a change of the Wi-Fi driver without a restart. Does it stay? Then it is the region in the chip, see above.
- **IPv6 does not come up, and the log says `wan6` is *down* and *setting up* again and again.** A former DHCPv6 program was still there. From 1.0.13 on the router stops that one itself.
- **An update stays at *Looking for the newest version*.** The download stopped halfway, and up to 1.0.10 the router then waits for a quarter of an hour. Restart the router and update again, or install it by hand with SSH, as above. From 1.0.11 on it tries again by itself.
- **`REMOTE HOST IDENTIFICATION HAS CHANGED`** with SSH, after you put it in the place of the old gateway: that is right, it is another device on that address. On your computer: `ssh-keygen -R <address>`.
- **A web browser warns about the certificate of your controller.** The MR8300 does not check that certificate when the controller has a private address (10.x, 172.16 to 31, 192.168.x), because it is one that the controller made
  itself. Read the settings only in a network that you trust.

### The internet is slower than the mesh

An access point does 400 Mbps to the router, but only 200 to the internet?

1. **Test the router itself:** its page, *Speed test*. Is that slow too? Then it is the line, the modem or step 2, and not the Wi-Fi.
2. **Turn *Smart Queues* off** in UniFi: *Settings, Internet*, your connection. For it the processor has to handle every packet by itself, without the fast path. On a fast line that can cost a lot of speed. Test with it on and off, and keep what you like best.
3. **Update the router to 1.0.24 and the access point to 1.1.17**, and wait five minutes. Before 1.0.24 the small programs that empty the ethernet could end up on the processor core that was busy with the radio. 1.0.22 and 1.1.16 were slower by themselves ([why](../eap245/README.md#the-most-speed-for-the-mesh)). Before 1.0.20, one of the four cores did everything between the internet and the Wi-Fi. Before 1.0.19, what came in over Wi-Fi or the mesh did not take the fast path.
4. **Is the router itself fast, and the mesh to the router too, but not the internet over the mesh?** Then first [let the router find the fastest way](#let-the-router-find-the-fastest-way) (from 1.0.25). If that does not help, see [two steps](#two-steps).
5. **Give the mesh a radio of its own**, and let it find the best channel: [the most speed for the mesh](../eap245/README.md#the-most-speed-for-the-mesh).
6. **Look at *Busiest core*** below the result on the access point (from 1.1.13). It says how busy the access point and the router were. The one that is at 93% or more is the limit. Is that the access point? Update it. Below that it says how many packets got lost on the way, and where (with the router on 1.0.22 and the access point on 1.1.16).
7. Test with a computer as well, on a cable. The small processor of an access point has to receive the whole test itself, besides the mesh.
8. Is no core busy, and is it still slow? [This measurement](measure/README.md) shows where packets get lost or wait.

#### Let the router find the fastest way

From 1.0.25 on, the router can find out itself which way of sharing the network work over its four processor cores is the fastest, and keep it. You run it by SSH:

1. Log in on the MR8300 with SSH and type: `python3 /usr/lib/gateway/ways.py`
2. Each time it says so (5 or 6 times), start the internet speed test on the page of the access point behind the mesh.
3. At the end it shows a table, and keeps the fastest way if it is at least 10 % faster than the way of now. Otherwise everything stays as it was.

It takes about 4 minutes. Nothing restarts, and the internet stays on.

Did the power go away during the tests? Then the router puts everything back when it starts.

Back to how it was: `python3 /usr/lib/gateway/ways.py back`

**Why does it matter?** Where the ethernet of this router hands packets over, Linux cannot see yet which connection they belong to. So sharing them over two cores by connection gives everything to one core. The way *flows* (from 1.0.27) uses the four queues of the ethernet chip instead, which does divide them by connection.

If the window is closed or you press Ctrl-C halfway, everything is put back as it was.

#### Two steps

*Overview*, **Range**, *Internet over the mesh*: **Turn on two steps** (from 1.0.24). It is off until you turn it on, and off again with the same button. Nothing restarts.

**What happened when we measured it?** On the one pair of devices where it was measured, it did not make the internet faster: 225 Mbps with two steps, and 179 to 258 Mbps without it. In a simulation it did help. We do not know yet why the internet over the mesh is slower than each half alone.

**What does it do?** For devices behind an access point on the mesh, the router takes a download in itself, at its own pace, and sends it on over the mesh. What is in it stays unreadable for the router, as before: `https` is only passed on.

**Does it work here?** Do the speed test on the access point **twice**, and look at the second one. The page of the router says how much went in two steps. Is it not faster? Turn it off again.

Good to know:

- It is for web traffic (TCP, ports 80, 443 and 8080) over IPv4. The rest goes as before: other ports, IPv6, and what a browser sends with QUIC. Devices on the router itself do not need it, and do not get it.
- **The firewall of UniFi stays in charge.** The first connection of a device to a server goes straight through all the rules. Only when they let it through and the server answers, the next ones to the same server go in two steps, for ten minutes. A rule that you change counts at once for new connections.
- Five connections in a row that do not get through? Then everything goes straight on for ten minutes. The same happens within half a minute when that program of the router is gone. An update or a restart of the router ends the connections that are open at that moment; apps make new ones by themselves.
- It costs the processor of the router more than the fast path. The first test with it shows if that is a limit.
- UniFi may count less traffic for these devices.

## How it was made

`build.sh` builds the images: `agent/` is the gateway half (Python), `files/` its services, `unifi-openwrt.patch` the changes to the access point half (on top of [`../eap245/unifi-openwrt.patch`](../eap245/unifi-openwrt.patch)),
and `installer/` the small system that Linksys's page installs. `python3 tests/test_mr8300.py` tests the gateway half. What is in the images, with licences: `dist/mr8300/mr8300-components.txt` and [SOURCES.md](../SOURCES.md).

Thanks to the people who found out how this router works: [OpenWrt](https://openwrt.org/toh/linksys/mr8300), and [Leo's notes](https://leo.leung.xyz/wiki/Linksys_MR8300).

[mr8300-install.bin]: https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/dist/mr8300/mr8300-install.bin
[mr8300-update.bin]: https://raw.githubusercontent.com/HeyvaertSeppe/project-unified/main/dist/mr8300/mr8300-update.bin
