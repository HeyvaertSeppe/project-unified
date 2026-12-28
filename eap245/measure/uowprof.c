// SPDX-License-Identifier: GPL-2.0
// Shows what the processor is busy with. About 1000 times a second it notes the address the processor was at (and the caller's),
// for a number of seconds. It only reads. OpenWrt's kernel has no profiler of its own on these devices.
#include <linux/module.h>
#include <linux/hrtimer.h>
#include <linux/proc_fs.h>
#include <linux/seq_file.h>
#include <linux/vmalloc.h>
#include <linux/ptrace.h>
#include <asm/irq_regs.h>

static unsigned int seconds = 10;
module_param(seconds, uint, 0444);
static u32 (*buf)[2];
static unsigned int max, n;
static struct hrtimer t;

static enum hrtimer_restart tick(struct hrtimer *h)
{
	struct pt_regs *r = get_irq_regs();
	unsigned int i = n;

	if (i >= max)
		return HRTIMER_NORESTART;
	buf[i][0] = r ? (user_mode(r) ? 1 : r->cp0_epc) : 0;
	buf[i][1] = r && !user_mode(r) ? r->regs[31] : 0;
	smp_store_release(&n, i + 1);
	hrtimer_forward_now(h, ns_to_ktime(991 * 1000));
	return HRTIMER_RESTART;
}

static int show(struct seq_file *m, void *v)
{
	unsigned int i, e = smp_load_acquire(&n);

	for (i = 0; i < e; i++)
		seq_printf(m, "%u %u\n", buf[i][0], buf[i][1]);
	return 0;
}

static int __init start(void)
{
	seconds = clamp(seconds, 1u, 30u);
	max = seconds * 1009;
	buf = vzalloc(array_size(max, sizeof(*buf)));
	if (!buf)
		return -ENOMEM;
	if (!proc_create_single("uowprof", 0400, NULL, show)) {
		vfree(buf);
		return -ENOMEM;
	}
	hrtimer_init(&t, CLOCK_MONOTONIC, HRTIMER_MODE_REL);
	t.function = tick;
	hrtimer_start(&t, ms_to_ktime(1), HRTIMER_MODE_REL);
	return 0;
}

static void __exit stop(void)
{
	hrtimer_cancel(&t);
	remove_proc_entry("uowprof", NULL);
	vfree(buf);
}

module_init(start);
module_exit(stop);
MODULE_DESCRIPTION("Notes what the processor is busy with");
MODULE_LICENSE("GPL");
