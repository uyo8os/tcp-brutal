# TCP Brutal 2.0.4 experiment

[Six paired follow-up runs](paired/summary.md) | [中文](WAN.zh.md)

## What changed

The congestion controller still uses the v2 socket ABI. The rate is now a scheduling budget with framing headroom, not a promise of delivered goodput. An unqueued group targets 96–98% of the setting. A member can pace faster between wakeups while group reservations limit the total. The group clock can catch up by at most 1 ms. The packet scheduler is approximate. It does not meter all headers or the extra copies. Do not treat this as a hard wire limit.

The window uses minimum RTT to avoid positive feedback from standing queues. Smoothing RTT above the baseline by more than max(3 ms, 5%) reduces the budget by up to 25 percentage points. When losses cluster, the window gets temporary headroom capped at the smaller of 128 segments and 25% of cwnd. This is a congestion control adjustment. Linux still marks losses, schedules retransmissions and handles RACK/TLP.

**Experimental IPv4 repair is off by default.** In an isolated test guest load the module with `insmod new.ko redundancy=1`. With Netfilter available, the local output hook considers only established Brutal TCP data already being retransmitted while multiple segments are marked lost. The leading two MSS from snd_una are eligible. There is no FEC and no change to client software. GSO aggregates, fragments and XFRM routes are excluded. The mechanism does not require inspecting VLESS.

The sender accrues a repair budget of one byte per 32 estimated ACKed bytes, capped at two MSS worth of copies. This estimate uses segment counts and MSS. At most 256 tasks can be pending globally. Each candidate has a private packet copy, held route and socket. After a 2–3 ms workqueue delay it rechecks connection state, outstanding sequence range, route, queue pressure and a 12 ms expiry. Copies re-enter local output with a recursion guard. The read-only copies counter counts successful local submissions, not remote recovery. A cumulative ACK does not expose every SACKed range. A redundant transmission may be wasted and may elicit DSACK. Avoid deployment without longer tests on the target kernel, offloads, network policy, namespace teardown and sustained concurrency.

## Trials

* [Final measurements](wan/summary.md) and [raw logs](wan/). The table uses base for v2.0.2, first for v2.0.3, new for v2.0.4 with redundancy, off for v2.0.4 without redundancy and bbr for the kernel BBR.
* [Pilot](pilot/summary.md) used a wider repair selector, 250 µs group lag and no extra socket catch-up allowance. It shares the baseline logs. Two earlier guest boots hit a kernel fault because a macro evaluated a transmit call twice. The call now executes once before the status macro. Those boots had no complete measurements and were discarded. All included runs reached COMPLETE. Earlier calibration with automatic socket sizing was excluded after window collapse.
* Two warmup seconds, six measured seconds. Independent receiver processes count in-order bytes. All connections in a group share a monotonic start and deadline. Three seeds per cell (101, 202, 303). Each multi test has four ordinary TCP clients, one namespace and one shared Brutal group, not four distinct access networks. Loss is forward only. Clean adds 200 ms RTT. Random and multi add 5% independent drops. Burst uses 1% probability of entering a bad state and 9% of leaving it, with all bad-state packets lost. Expected steady loss is 10%, mean burst 11.1 packets. The clean profile has no injected loss but the queue can overflow.
* Sender → forwarding namespace → receiver over veth, segmentation/receive offloads disabled. Netem is on the router, with 100 ms each way, forward capacity 100 or 1000 Mbit/s and about 240 ms total forward queue including propagation. Correction: the runner set the TCP autotuning maxima to 128 MiB, but did not request fixed socket buffers. The 32 MiB figure previously listed here was incorrect. The 9000 MTU run is a separate packet-rate sensitivity check.
* Throughput is the median of aggregate Mbps per seed. SRTT is sampled roughly every 50 ms. Each run reports the largest per-flow p95 SRTT and longest interval without in-order reads (including the measurement edges). These are different measures. SRTT includes the simulated 200 ms, scheduling, ACK processing and queuing. Jain fairness uses the per-client rates. Copies include warmup and teardown. Raw repair counters reset on module reload. Qdisc byte counters are diagnostic only.
* Ubuntu 7.0.0-43-generic x86-64, QEMU 11.2.0 WHPX, 2 vCPUs, 1536 MiB RAM per guest. Guests overlapped on one host. These are short software-emulated paths and not a physical line-rate test. Low-delay calibration with automatic buffers reached about 481 Mbps with BBR at MTU 1500. Host scheduling, virtual timers, socket buffering and queue drops all affect results. The short runs and shared CPU do not establish statistical significance. Treat the 1000 setting as the configured bottleneck, not a guarantee of gigabit delivery. No actual subscriber traffic was used.

## Reproduction

Use the Ubuntu tools listed in [the earlier lab](README.md). From an empty directory set PLUS to the absolute fork path, MODULES to the matching Ubuntu module directory and KERNEL_DIR to its headers. Run `bash "$PLUS/bench/wan-build.sh"`. Build needs full Git history for both baselines. Each image includes its test plan. For each generated image boot a separate guest with the matching kernel. Example for a WHPX host:

```sh
qemu-system-x86_64 -accel whpx -m 1536 -smp 2 -display none -nodefaults \
  -serial file:rep100.txt -no-reboot -kernel vmlinuz-7.0.0-43-generic \
  -initrd rep100.img -append "console=ttyS0 panic=1 quiet nokaslr"
```

Move paired.txt to a separate directory. Use `python3 bench/paired-report.py paired.txt` for the six-seed follow-up, alternating default 2.0.4 with the original on one guest. Keep only the nine main console text files in one folder. Run `python3 bench/wan-report.py FOLDER` from the repo to validate controller IDs, kernel errors, completion and sample counts. The old bench/qemu.sh experiment in README.md should be run from commit 42dfda1.
