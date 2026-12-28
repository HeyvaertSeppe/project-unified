// SPDX-License-Identifier: GPL-2.0
/* Fewer confirmations (TCP ACKs) over the air during a fast download.
 *
 * A computer confirms every second packet of a download with a small one. Each of these costs an access point with one processor
 * core about as much as a full one, and they take turns on the air with the download. But a confirmation says "I have everything
 * up to here", so a later one takes the place of all before it. While there are many, this keeps one for up to 3 ms, and passes on
 * only the last. The same idea is known as "ack-filter" of CAKE in Linux.
 *
 * Only the plainest confirmations are touched: no data, no flag but ACK, no option but a timestamp. Those that say that something
 * is missing (the same number once more, or with SACK) go on at once, and none of them is lost.
 */
#include <linux/module.h>
#include <linux/netdevice.h>
#include <linux/etherdevice.h>
#include <linux/netfilter.h>
#include <linux/hrtimer.h>
#include <linux/if_vlan.h>
#include <linux/ip.h>
#include <linux/ipv6.h>
#include <linux/tcp.h>
#include <net/net_namespace.h>

static char *dev = "eth0";
module_param(dev, charp, 0444);
MODULE_PARM_DESC(dev, "Where the confirmations come in");
static unsigned int hold_us = 3000;
module_param(hold_us, uint, 0644);
MODULE_PARM_DESC(hold_us, "How long one waits for a later one, in microseconds; 0 = off");
static unsigned int busy = 1000;
module_param(busy, uint, 0644);
MODULE_PARM_DESC(busy, "From how many confirmations a second on");
static unsigned long seen, left_out;
module_param(seen, ulong, 0444);
module_param(left_out, ulong, 0444);

#define FLOWS 64
#define MOST 8		/* so many into one, at most: the sender should not go in jerks */

static struct slot {
	struct sk_buff *skb;
	unsigned int merged;
} slots[FLOWS];
static unsigned int waiting;
static struct sk_buff_head out;		/* those that go on with the timer */
static DEFINE_SPINLOCK(lock);
static DEFINE_PER_CPU(bool, again);	/* these are our own */
static struct hrtimer timer;
static bool hooked;

struct look {
	const struct tcphdr *th;
	unsigned int hash;
	bool pure;
};

static bool look_at(struct sk_buff *skb, struct look *l)
{
	unsigned int off, len, opt;
	const struct tcphdr *th;
	u32 h;

	if (skb->protocol == htons(ETH_P_IP)) {
		const struct iphdr *ip = (void *)skb->data;

		if (skb_headlen(skb) < sizeof(*ip) + sizeof(*th) || ip->ihl != 5 || ip->version != 4 ||
		    ip->protocol != IPPROTO_TCP || (ip->frag_off & htons(0x3fff)))
			return false;
		off = sizeof(*ip);
		len = ntohs(ip->tot_len);
		h = (__force u32)(ip->saddr ^ ip->daddr);
	} else if (skb->protocol == htons(ETH_P_IPV6)) {
		const struct ipv6hdr *ip = (void *)skb->data;

		if (skb_headlen(skb) < sizeof(*ip) + sizeof(*th) || ip->version != 6 || ip->nexthdr != IPPROTO_TCP)
			return false;
		off = sizeof(*ip);
		len = off + ntohs(ip->payload_len);
		h = (__force u32)(ip->saddr.s6_addr32[3] ^ ip->daddr.s6_addr32[3] ^ ip->saddr.s6_addr32[2] ^ ip->daddr.s6_addr32[2]);
	} else {
		return false;
	}
	th = (void *)(skb->data + off);
	h ^= ntohs(th->source) ^ ((u32)ntohs(th->dest) << 16);
	l->hash = (h * 0x9e3779b1u) >> 26;
	BUILD_BUG_ON(FLOWS != 1 << (32 - 26));
	l->th = th;

	opt = th->doff * 4;
	l->pure = len <= skb->len && len == off + opt && skb_headlen(skb) >= off + opt &&
		  (tcp_flag_word(th) & htonl(0x0fff0000)) == TCP_FLAG_ACK &&
		  (opt == sizeof(*th) ||
		   (opt == sizeof(*th) + 12 && *(__be32 *)(th + 1) == htonl(0x0101080a)));
	return true;
}

/* the same connection, on the same way */
static bool same(const struct sk_buff *a, const struct tcphdr *at, const struct sk_buff *b)
{
	const struct tcphdr *bt;

	if (a->protocol != b->protocol || a->vlan_all != b->vlan_all || a->dev != b->dev ||
	    memcmp(skb_mac_header(a), skb_mac_header(b), 2 * ETH_ALEN))
		return false;
	if (a->protocol == htons(ETH_P_IP)) {
		const struct iphdr *x = (void *)a->data, *y = (void *)b->data;

		if (x->saddr != y->saddr || x->daddr != y->daddr || x->tos != y->tos)
			return false;
		bt = (void *)(y + 1);
	} else {
		const struct ipv6hdr *x = (void *)a->data, *y = (void *)b->data;

		if (memcmp(&x->saddr, &y->saddr, 32) || *(__be32 *)x != *(__be32 *)y)
			return false;
		bt = (void *)(y + 1);
	}
	return at->source == bt->source && at->dest == bt->dest;
}

static const struct tcphdr *tcp_of(const struct sk_buff *skb)
{
	return (void *)(skb->data + (skb->protocol == htons(ETH_P_IP) ? sizeof(struct iphdr) : sizeof(struct ipv6hdr)));
}

static unsigned long since;

static bool many(void)
{
	static unsigned int n;
	static bool yes;

	seen++;
	n++;
	if (time_after(jiffies, since + HZ / 10)) {
		yes = !time_after(jiffies, since + HZ / 5) && n >= busy / 10;
		since = jiffies;
		n = 0;
	}
	return yes;
}

static ktime_t wait(void)
{
	return ns_to_ktime(clamp(hold_us, 100u, 20000u) * 1000ull);
}

static unsigned int hook(void *priv, struct sk_buff *skb, const struct nf_hook_state *state)
{
	unsigned int verdict = NF_ACCEPT;
	struct look l;
	struct slot *s;
	s32 newer;

	if (this_cpu_read(again) || skb_is_nonlinear(skb) || !look_at(skb, &l))
		return NF_ACCEPT;
	if (!l.pure && !waiting)
		return NF_ACCEPT;

	spin_lock_bh(&lock);
	s = &slots[l.hash];
	if (l.pure && (!many() || !hold_us) && !s->skb)
		goto done;

	if (s->skb && same(skb, l.th, s->skb)) {
		newer = (s32)(ntohl(l.th->ack_seq) - ntohl(tcp_of(s->skb)->ack_seq));
		if (!l.pure) {
			/* says the same and more */
			if (newer >= 0 && l.th->ack) {
				consume_skb(s->skb);
				s->skb = NULL;
				waiting--;
				left_out++;
			}
			goto done;
		}
		if (newer <= 0)		/* once more the same, or an older one: both count */
			goto done;
		consume_skb(s->skb);
		left_out++;
		s->skb = NULL;
		waiting--;
		if (++s->merged >= MOST || !hold_us)
			goto done;	/* this one goes on now */
	} else {
		if (!l.pure)
			goto done;
		if (s->skb) {		/* another connection in this place */
			__skb_queue_tail(&out, s->skb);
			s->skb = NULL;
			waiting--;
		}
		s->merged = 0;
	}
	if (skb_shared(skb))
		goto done;
	s->skb = skb;
	waiting++;
	if (!hrtimer_active(&timer))
		hrtimer_start(&timer, wait(), HRTIMER_MODE_REL_SOFT);
	verdict = NF_STOLEN;
done:
	spin_unlock_bh(&lock);
	return verdict;
}

static void collect(struct sk_buff_head *q)
{
	int i;

	__skb_queue_head_init(q);
	spin_lock_bh(&lock);
	skb_queue_splice_tail_init(&out, q);
	for (i = 0; waiting && i < FLOWS; i++)
		if (slots[i].skb) {
			__skb_queue_tail(q, slots[i].skb);
			slots[i].skb = NULL;
			slots[i].merged = 0;
			waiting--;
		}
	spin_unlock_bh(&lock);
}

static enum hrtimer_restart go_on(struct hrtimer *t)
{
	struct sk_buff_head q;
	struct sk_buff *skb;

	collect(&q);
	this_cpu_write(again, true);
	while ((skb = __skb_dequeue(&q)))
		netif_receive_skb(skb);
	this_cpu_write(again, false);
	if (!READ_ONCE(waiting))
		return HRTIMER_NORESTART;
	hrtimer_forward_now(t, wait());		/* one came in on another processor */
	return HRTIMER_RESTART;
}

static struct nf_hook_ops ops = {
	.hook = hook,
	.pf = NFPROTO_NETDEV,
	.hooknum = NF_NETDEV_INGRESS,
	.priority = 0,
};

static void unhook(void)
{
	struct sk_buff_head q;

	if (!hooked)
		return;
	hooked = false;
	nf_unregister_net_hook(&init_net, &ops);
	synchronize_net();
	hrtimer_cancel(&timer);
	collect(&q);
	__skb_queue_purge(&q);
	dev_put(ops.dev);
	ops.dev = NULL;
}

static int event(struct notifier_block *nb, unsigned long what, void *ptr)
{
	if (what == NETDEV_UNREGISTER && hooked && netdev_notifier_info_to_dev(ptr) == ops.dev)
		unhook();
	return NOTIFY_DONE;
}
static struct notifier_block nb = { .notifier_call = event };

static int __init start(void)
{
	int err;

	since = jiffies;
	__skb_queue_head_init(&out);
	hrtimer_init(&timer, CLOCK_MONOTONIC, HRTIMER_MODE_REL_SOFT);
	timer.function = go_on;
	ops.dev = dev_get_by_name(&init_net, dev);
	if (!ops.dev)
		return -ENODEV;
	err = nf_register_net_hook(&init_net, &ops);
	if (err) {
		dev_put(ops.dev);
		return err;
	}
	hooked = true;
	err = register_netdevice_notifier(&nb);
	if (err)
		unhook();
	return err;
}

static void __exit stop(void)
{
	unregister_netdevice_notifier(&nb);	/* tells of an UNREGISTER for each device: unhook() is done by it */
	unhook();
}

module_init(start);
module_exit(stop);
MODULE_DESCRIPTION("Fewer TCP confirmations over the air during a fast download");
MODULE_LICENSE("GPL");
