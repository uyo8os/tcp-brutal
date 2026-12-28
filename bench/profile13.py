"""Instrument a disposable copy of brutal_repair.c; never use for release."""
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
if not (root / ".profile-only").is_file():
    raise SystemExit("requires a disposable .profile-only build directory")
file = root / "brutal_repair.c"
src = file.read_text()

def patch(old, new):
    global src
    assert src.count(old) == 1, old
    src = src.replace(old, new)

params = """
static atomic64_t scan_ns, lock_ns, copy_ns, stats_ns, locks, retries, max_lock;
static int cost_get(char *buf, const struct kernel_param *kp)
{
    return scnprintf(buf, PAGE_SIZE, "%lld\\n", atomic64_read((atomic64_t *)kp->arg));
}
static const struct kernel_param_ops cost_ops = {.get = cost_get};
"""
for name in "scan_ns lock_ns copy_ns stats_ns locks retries max_lock".split():
    params += f"module_param_cb({name}, &cost_ops, &{name}, 0444);\n"
patch("static LIST_HEAD(watches);", params + "static LIST_HEAD(watches);")
patch("    LIST_HEAD(batch);", "    u64 started = ktime_get_ns();\n    LIST_HEAD(batch);")
patch("        list_del(&r->node);\n        lock_sock(sk);", """
        u64 before, elapsed;
        list_del(&r->node);
        before = ktime_get_ns();
        lock_sock(sk);
        elapsed = ktime_get_ns() - before;
        atomic64_inc(&locks);
        atomic64_add(elapsed, &lock_ns);
        if (elapsed > atomic64_read(&max_lock))
            atomic64_set(&max_lock, elapsed);""")
patch("    spin_unlock_bh(&watch_lock);\n}", """    spin_unlock_bh(&watch_lock);
    atomic64_add(ktime_get_ns() - started, &scan_ns);
}""")
patch("    r->copy = skb_copy(skb, GFP_ATOMIC);", """    {
        u64 before = ktime_get_ns();
        r->copy = skb_copy(skb, GFP_ATOMIC);
        atomic64_add(ktime_get_ns() - before, &copy_ns);
    }""")
patch("    if (why == D_first_retry)", """    u64 before = ktime_get_ns();
    if (why == D_first_retry)""")
patch("                decision_name[why]);", """                decision_name[why]);
    atomic64_add(ktime_get_ns() - before, &stats_ns);""")
patch("    if (ca->replaying || !len)", """    if (ca->replaying || !len)""")
patch("    r->candidate = atomic_inc_return(&head_retries);", """    atomic64_inc(&retries);
    r->candidate = atomic_inc_return(&head_retries);""")
file.write_text(src)
