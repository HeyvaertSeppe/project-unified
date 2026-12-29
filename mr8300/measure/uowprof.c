// SPDX-License-Identifier: GPL-2.0
// Shows what the four cores of the router are busy with. About 1000 times a second each core notes the address it was at, the caller's,
// and which program had the turn, for a number of seconds. It only reads. OpenWrt's kernel has no profiler of its own on this device.
#include <linux/module.h>
#include <linux/hrtimer.h>
#include <linux/percpu.h>
#include <linux/proc_fs.h>
#include <linux/ptrace.h>
#include <linux/sched.h>
#include <linux/seq_file.h>
#include <linux/smp.h>
#include <linux/vmalloc.h>
#include <asm/irq_regs.h>

static unsigned int seconds = 6;
module_param(seconds, uint, 0444);
struct look { u32 at, by, who; };
static struct look *buf;
static unsigned int max;
static DEFINE_PER_CPU(struct hrtimer, timer);
static DEFINE_PER_CPU(unsigned int, seen);

static enum hrtimer_restart tick(struct hrtimer *h)
{
	unsigned int cpu = smp_processor_id(), i = this_cpu_read(seen);
	struct pt_regs *r = get_irq_regs();
	struct look *l = buf + cpu * max + i;

	if (i >= max)
		return HRTIMER_NORESTART;
	l->at = r ? (user_mode(r) ? 1 : instruction_pointer(r)) : 0;
#ifdef CONFIG_ARM
	l->by = r && !user_mode(r) ? r->ARM_lr : 0;
#endif
	l->who = is_idle_task(current) ? 0 : task_pid_nr(current);
	smp_store_release(this_cpu_ptr(&seen), i + 1);
	hrtimer_forward_now(h, ns_to_ktime(991 * 1000));
	return HRTIMER_RESTART;
}

static void begin(void *x)
{
	struct hrtimer *t = this_cpu_ptr(&timer);

	hrtimer_init(t, CLOCK_MONOTONIC, HRTIMER_MODE_REL_PINNED);
	t->function = tick;
	hrtimer_start(t, ns_to_ktime((1000 + 250 * smp_processor_id()) * 1000), HRTIMER_MODE_REL_PINNED);
}

static void *first(struct seq_file *m, loff_t *pos) { return *pos < (loff_t)max * nr_cpu_ids ? pos : NULL; }
static void *next(struct seq_file *m, void *v, loff_t *pos) { ++*pos; return first(m, pos); }
static void last(struct seq_file *m, void *v) { }

static int show(struct seq_file *m, void *v)
{
	unsigned int n = *(loff_t *)v, cpu = n / max;
	struct look *l = buf + n;

	if (cpu_possible(cpu) && n % max < smp_load_acquire(per_cpu_ptr(&seen, cpu)))
		seq_printf(m, "%u %u %u %u\n", cpu, l->at, l->by, l->who);
	return 0;
}

static const struct seq_operations ops = { .start = first, .next = next, .stop = last, .show = show };

static int __init start(void)
{
	seconds = clamp(seconds, 1u, 30u);
	max = seconds * 1009;
	buf = vzalloc(array3_size(max, nr_cpu_ids, sizeof(*buf)));
	if (!buf)
		return -ENOMEM;
	if (!proc_create_seq("uowprof", 0400, NULL, &ops)) {
		vfree(buf);
		return -ENOMEM;
	}
	on_each_cpu(begin, NULL, 1);
	return 0;
}

static void __exit stop(void)
{
	int cpu;

	for_each_online_cpu(cpu)
		hrtimer_cancel(per_cpu_ptr(&timer, cpu));
	remove_proc_entry("uowprof", NULL);
	vfree(buf);
}

module_init(start);
module_exit(stop);
MODULE_DESCRIPTION("Notes what the cores are busy with");
MODULE_LICENSE("GPL");
