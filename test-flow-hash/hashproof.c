// SPDX-License-Identifier: GPL-2.0
/* Reads only. For received packets of a DSA conduit with out-of-band tags: how many different flow hashes does the
 * kernel see today, and how many when the protocol is taken from the Ethernet header?
 */
#include <linux/module.h>
#include <linux/netdevice.h>
#include <linux/etherdevice.h>
#include <net/net_namespace.h>

static char *dev = "eth0";
module_param(dev, charp, 0444);
static unsigned int packets, today, fixed;
module_param(packets, uint, 0444);
module_param(today, uint, 0444);
module_param(fixed, uint, 0444);
static DECLARE_BITMAP(seen_today, 1024);
static DECLARE_BITMAP(seen_fixed, 1024);

static int look(struct sk_buff *skb, struct net_device *in, struct packet_type *pt, struct net_device *orig)
{
	struct sk_buff *c = packets < 20000 ? skb_clone(skb, GFP_ATOMIC) : NULL;

	if (c) {
		packets++;
		skb_clear_hash(c);
		if (!test_and_set_bit(skb_get_hash(c) & 1023, seen_today))
			today++;
		skb_clear_hash(c);
		c->protocol = eth_hdr(c)->h_proto;
		if (!test_and_set_bit(skb_get_hash(c) & 1023, seen_fixed))
			fixed++;
		kfree_skb(c);
	}
	consume_skb(skb);
	return 0;
}

static struct packet_type tap = { .type = cpu_to_be16(ETH_P_XDSA), .func = look };

static int __init start(void)
{
	tap.dev = dev_get_by_name(&init_net, dev);
	if (!tap.dev)
		return -ENODEV;
	dev_add_pack(&tap);
	return 0;
}

static void __exit stop(void)
{
	dev_remove_pack(&tap);
	dev_put(tap.dev);
}

module_init(start);
module_exit(stop);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Counts flow hashes of frames with out-of-band DSA tags");
