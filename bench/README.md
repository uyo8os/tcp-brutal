# TCP Brutal 2.0.3 experimental fork

The baseline is [upstream 2.0.2](https://github.com/HyNetworks/tcp-brutal/tree/926915970780324448f7d37f502be2fba20e89f3). The module name, congestion controller name, 20-byte socket option and v2 group scheduler are unchanged. Replacing a module affects every application using it. The supplied tests run in disposable guests only.

## Changes

* Per socket, reuse the four counters as 250 ms buckets. The current and previous buckets supply the fast signal, and all four supply the longer signal. Depending on bucket alignment the spans are 250–500 ms and 750–1000 ms. At least 50 total samples and 32 recent samples are needed to weight a rising loss estimate 3:1 toward the fast signal.
* Use parts per thousand for loss accounting. Cap pacing compensation at 1.25 times the configured rate as before. The group uses compensated rates, so the configured target is **not a wire cap**.
* On loss, allow up to 50% extra congestion window when smoothed RTT is at most 1.5 times the measured minimum. Pacing and the TCP window clamp still apply. This does not change TCP loss detection, create duplicate packets, or infer a subscriber's access speed.

## Method

Ubuntu 7.0.0-43-generic, x86-64, QEMU TCG, two virtual CPUs and 768 MiB per VM. Each profile uses its own sender and receiver network namespaces on a veth pair, MTU 1500. TSO, GSO and GRO are disabled. Each suite runs four profiles concurrently. Some guest runs overlap on the host. No physical WAN or VLESS client was involved.

Each flow is a new ordinary TCP connection. After accept the sender selects the actual kernel controller. Brutal uses group 42 with one active socket per namespace and gain 20. BBR uses the guest's stock tcp_bbr without a separate pacing cap. All flows see the same 10 Mbit/s forward Netem setting, 300-packet queue and half the specified delay in each direction. Drops at the sender qdisc interact with TCP pacing. Netem rate timing and loss placement do not implement a strict physical port shaper.

Measure in-order bytes returned to the receiver within 12 seconds from connect completion, including startup and stalls. Exclude the read crossing the deadline. Receiver data is authoritative. Sender counters include in-flight bytes at teardown. Three seeds (101, 202, 303) rotate algorithm order. Same seeds do not guarantee identical drop sequences across algorithms. Tables show median Mbit/s, ratios of medians and paired wins by seed. Three runs per cell are exploratory. Differences near 1–3% may be timing noise. Inspect the raw samples before drawing conclusions, especially for BBR with severe loss.

| Profile | RTT added | Forward loss | Reverse loss |
|---|---:|---|---:|
| normal | 80 ms | 1% independent | 0 |
| high | 220 ms | none | 0 |
| random | 200 ms | 5% independent | 0 |
| burst | 200 ms | Gilbert–Elliott, 1% enter, 19% leave, about 5% long-run loss | 0 |
| loss10, loss15, loss20 | 220 ms | 10%, 15%, 20% independent | 1% |
| train | 220 ms | Gilbert–Elliott, 1% enter, 9% leave, about 10% long-run loss | 1% |

Both burst models drop all packets in the bad state and none in the good state. Only one download per path was tested. This does not measure fairness, short requests, upload speed or production CPU cost.

## Results

The most repeatable improvements are small. With an 8 Mbit/s target, the two burst profiles improved by 2.71% and 2.51% over 2.0.2. Independent 15% loss regressed at both settings. The large lead over BBR under 20% loss is mostly present in 2.0.2 already.

At a 10 Mbit/s target, the moderate burst profile gained 4.68% but final median SRTT rose from 329 to 654 ms. Even the no-loss control moved by 5.58% with no loss-triggered window change. This variation prevents attributing small changes to the patch. Do not treat these results as a production speedup guarantee.

Both full-rate guests powered down with COMPLETE before a host wrapper error caused by editing the logging pipeline while Bash was running. Both complete sets of 36 rows were recovered from their console logs. The reporting script checks sample identities, version IDs and byte counts.

### 8 Mbit/s Brutal target

| Scenario | BBR | v2.0.2 | v2.0.3 | vs v2.0.2 | vs BBR | Wins vs v2.0.2 |
|---|---:|---:|---:|---:|---:|---:|
| normal | 8.888 | 7.828 | 7.928 | +1.28% | -10.80% | 3/3 |
| high | 8.301 | 7.540 | 7.628 | +1.17% | -8.10% | 2/3 |
| random | 7.451 | 7.305 | 7.443 | +1.89% | -0.10% | 2/3 |
| burst | 7.788 | 7.550 | 7.755 | +2.71% | -0.43% | 3/3 |
| loss10 | 6.876 | 6.920 | 6.996 | +1.11% | +1.75% | 3/3 |
| loss15 | 6.701 | 6.998 | 6.837 | -2.30% | +2.03% | 2/3 |
| loss20 | 2.851 | 6.789 | 6.809 | +0.30% | +138.82% | 2/3 |
| train | 7.538 | 7.447 | 7.634 | +2.51% | +1.27% | 3/3 |


Median final sender SRTT (ms), sampled at teardown, not a time average or latency percentile.

| Profile | BBR | v2.0.2 | v2.0.3 |
|---|---:|---:|---:|
| normal | 104.0 | 84.7 | 84.4 |
| high | 257.7 | 224.9 | 224.7 |
| random | 230.0 | 204.4 | 205.4 |
| burst | 206.5 | 205.0 | 203.8 |
| loss10 | 225.2 | 224.3 | 225.2 |
| loss15 | 224.4 | 225.5 | 224.9 |
| loss20 | 224.2 | 226.1 | 224.5 |
| train | 230.4 | 224.5 | 225.2 |

### 10 Mbit/s Brutal target

| Scenario | BBR | v2.0.2 | v2.0.3 | vs v2.0.2 | vs BBR | Wins vs v2.0.2 |
|---|---:|---:|---:|---:|---:|---:|
| normal | 8.727 | 8.490 | 9.013 | +6.16% | +3.28% | 3/3 |
| high | 8.184 | 8.613 | 9.094 | +5.58% | +11.12% | 2/3 |
| random | 6.874 | 8.327 | 8.506 | +2.15% | +23.74% | 2/3 |
| burst | 7.672 | 8.100 | 8.480 | +4.68% | +10.53% | 2/3 |
| loss10 | 6.459 | 7.646 | 8.076 | +5.62% | +25.03% | 2/3 |
| loss15 | 5.617 | 7.837 | 7.679 | -2.01% | +36.71% | 1/3 |
| loss20 | 3.065 | 7.269 | 7.520 | +3.45% | +145.38% | 3/3 |
| train | 7.526 | 8.472 | 8.511 | +0.46% | +13.09% | 1/3 |


Median final sender SRTT (ms), sampled at teardown, not a time average or latency percentile.

| Profile | BBR | v2.0.2 | v2.0.3 |
|---|---:|---:|---:|
| normal | 87.5 | 163.6 | 424.2 |
| high | 226.1 | 300.9 | 584.7 |
| random | 206.6 | 294.9 | 564.3 |
| burst | 205.8 | 328.7 | 654.1 |
| loss10 | 224.8 | 377.6 | 297.6 |
| loss15 | 226.2 | 323.2 | 339.5 |
| loss20 | 226.3 | 358.0 | 274.7 |
| train | 225.1 | 311.6 | 459.9 |

## Reproduce

On x86-64 Linux use matching Ubuntu kernel image, headers and zstd-compressed modules, GCC with static libc, make, iproute2 with Netem seed support, ethtool, static BusyBox, cpio, zstd and QEMU x86. The guest loader assumes the Ubuntu library layout and standalone veth, sch_netem and tcp_bbr modules. Run from this checkout. No host module installation is required.

```bash
set -eu
export PLUS="$PWD"
TMP=$(mktemp -d)
export BASE="$TMP/base"
mkdir "$BASE"
git archive 926915970780324448f7d37f502be2fba20e89f3 | tar -x -C "$BASE"
K=7.0.0-43-generic
export MODULES="/lib/modules/$K" IMAGE="/boot/vmlinuz-$K"
export KERNEL_DIR="$MODULES/build"
(cd "$BASE" && make -j4)
for rate in 1000000 1250000; do
  for suite in common stress; do
    work="$TMP/$rate-$suite"
    mkdir "$work"
    (cd "$work" && TARGET_BPS=$rate bash "$PLUS/bench/qemu.sh" "$suite" > console.txt)
    grep -q '^COMPLETE' "$work/console.txt"
  done
  python3 bench/report.py "$TMP/$rate-common/console.txt" "$TMP/$rate-stress/console.txt"
done
```

To audit the saved rows run `python3 bench/report.py bench/8mbps.txt` or `python3 bench/report.py bench/10mbps.txt`. TARGET_BPS is in bytes per second. The hosted installer targets the fork's master branch and needs a published release with the DKMS tarball. For an unpublished build use `make dkms-tarball` and the local installer option on a disposable Linux test host.