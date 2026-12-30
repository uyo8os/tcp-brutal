# <img src="logo.png" width="400">

TCP Brutal is [Hysteria](https://hysteria.network/)'s congestion control algorithm ported to TCP, as a Linux kernel module. Information about Brutal itself can be found in the [Hysteria documentation](https://hysteria.network/docs/advanced/Full-Server-Config/#bandwidth-behavior-explained).

### v2.0.21

When the send queue is drained and only one to three confirmed losses remain, SACK recovery can shorten the first two retry intervals even during ACK silence. Subsequent timeout calculations follow v2.0.20. Pacing and switch defaults are unchanged. Brief outages can incur an extra retry and some recovery times can still increase. Stop services using the module before upgrading. [Test results](bench/core21/early/README.zh.md)

### v2.0.20

Upgrading from v2.0.18 leaves two switches, window (off) and recovery (on). The previous redundancy, confirm and stats commands are removed. One simulated burst-loss run showed 7.3% lower throughput than upstream v2.0.2. Results varied by workload. [Test results](bench/core20/final/README.zh.md)

SACK head recovery and adaptive backoff protection share one independent switch, **on by default**. Use `sudo brutalctl recovery status`, `sudo brutalctl recovery off` or `sudo brutalctl recovery on` with the matching tool and loaded module. An unset saved value leaves the default on unless overridden. Changes affect future loss decisions on existing connections without rescheduling pending timers. Disabling restores v2.0.18 timeout handling.

When later data has arrived but a gap blocks delivery, the module bounds native retry delays. Only confirmed losses in nearly complete flights qualify for extended protection. Extension stops after 24 seconds of silence. The usual limit is 13 timeouts. With at least 64 SACKed packets, one to three confirmed losses remaining and inbound traffic within the current RTO, the first six retry delays may be shorter and protection can extend through timeout 16. Outages can cause more retries. This does not generate redundancy copies or change pacing. [Test results](bench/core19/dynamic/README.zh.md)

### v2.0.18

The core limits unsent data and paces persistent SACK gaps even with all three optional features off. The stable release keeps beta.1 pacing and temporarily enables Linux bounded linear retries on established, drained flows entering loss recovery with 1–3 packets outstanding, a nonzero receive window and at least 16 MSS acknowledged. Explicit TCP_THIN_LINEAR_TIMEOUTS settings made while using Brutal take precedence. This may increase early retries during an outage. Larger SACK backlogs can still trigger exponential backoff. No sysctl changes are required. [Test results (Chinese)](bench/core18/STABLE.zh.md)

[v2.0.14 recovery experiments](bench/GUARD.zh.md)

[v2.0.13 experimental recovery results](bench/urgent/summary.md) · [Analysis and limits (Chinese)](bench/URGENT.zh.md)

[v2.0.12 per-connection backoff trials](bench/backoff/summary.md) · [Results and deployment limits (Chinese)](bench/BACKOFF.zh.md)

[v2.0.11 packet arrival and delivery trials](bench/arrival/summary.md) · [Results and deployment limits (Chinese)](bench/ARRIVAL.zh.md)

[v2.0.10 experimental RACK and native retry trials](bench/focus/summary.md) · [Results and deployment limits (Chinese)](bench/FOCUS.zh.md)

[v2.0.9 cumulative ACK and SACK trials](bench/dual/summary.md) · [Methods and rollout notes (Chinese)](bench/DUAL.zh.md)

[v2.0.8 watchdog and outage trials](bench/timer/summary.md) · [Design and limitations (Chinese)](bench/TIMER.zh.md)

[v2.0.7 head-of-line tests](bench/head/summary.md) · [Methods and limitations (Chinese)](bench/HEAD.zh.md)

[v2.0.6 longer TCP tests](bench/long/summary.md) · [RACK and selective retransmission (Chinese)](bench/LONG.zh.md)

[v2.0.5 high-BDP experiments](bench/loss/summary.md) · [Method and limitations (Chinese)](bench/LOSS.zh.md)

[uyo8os/tcp-brutal](https://github.com/uyo8os/tcp-brutal) is an experimental fork of TCP Brutal 2.0.2. See the [2.0.4 experiments](bench/WAN.md) and [2.0.3 baseline](bench/README.md). Online installs verify the SHA256 checksum from the fork release. Use `upgrade --version v2.0.12` or `rollback --version v2.0.12-beta.1` with the installer. Beta releases require an explicit version. See the [release guide (Chinese)](RELEASE.zh.md).

**中文文档：[README.zh.md](README.zh.md)**

> **New in v2:** TCP Brutal no longer needs special support from the application. Set a rate for a destination once, and every connection to it uses Brutal, any program, any TCP-based protocol. Stop waiting and use it right now!

https://github.com/user-attachments/assets/26c5ab0d-759b-4499-a891-c533a8b975ce

## Quick start

### Install

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/uyo8os/tcp-brutal/master/scripts/install_dkms.sh)
```

This installs the kernel module through DKMS and the `brutalctl` tool to `/usr/local/bin`. Linux 5.10 or later is required.

On NixOS with flakes, add the module to your `flake.nix`; it provides `brutalctl` as well:

```nix
{
  inputs.tcp-brutal.url = "github:uyo8os/tcp-brutal";
  
  outputs = { nixpkgs, tcp-brutal, ... }: {
    nixosConfigurations.myHost = nixpkgs.lib.nixosSystem {
      system = "x86_64-linux";
      modules = [
        # ... your configuration.nix ...
        tcp-brutal.nixosModules.default
        { boot.tcp-brutal.enable = true; }
      ];
    };
  };
}
```

### Use it for a destination

Run this on the side that sends the data. For downloads from your server, that is the server:

```bash
# Everything sent to 203.0.113.5 shares 100 Mbps, whichever program sends it
brutalctl add 203.0.113.5/32 100
```

The number is the total for all connections to that destination, which should be what the receiving side's link can actually take. A single active connection gets all of it; several share it. No application support is needed: a plain web server, proxy tool, rsync or SSH to that address is covered.

```bash
brutalctl list                   # rules, and how many connections each one has right now
brutalctl add 203.0.113.5/32 50  # change the rate; existing connections follow immediately
brutalctl del 203.0.113.5/32
brutalctl flush
```

**A connection picks up a rule only when it is established, so add rules before making the connections that should use them; running programs need no restart, but their existing connections are unaffected. After that, `add` on the same prefix changes the rate live for every connection in the group, and `del` stops new connections from matching while existing ones keep the old rate until they close.**

Rules do not survive a reboot; put the `add` commands in a boot script if needed.

### Check that it works

Download something from the server and watch the rate, or use the speed test in [example](example): the client opens several connections that share one rate as a group.

```bash
# Server, listening on TCP port 1234
python server.py -p 1234

# Client, connect to example.com:1234, download at 50 Mbps in total
# over 4 connections (-n) for 10 seconds (-t)
python client.py -p 1234 example.com 50
```

The example speaks to the module directly and works without a rule. **With a rule for the client's address in place, the rule's rate wins.**

## Live controls

Use `sudo brutalctl status` to check the loaded module, running values and saved settings. An unset saved value means no explicit setting. Use matching tool and module builds.

| Control | Default | Commands |
| --- | --- | --- |
| SACK head recovery and adaptive backoff | on | `sudo brutalctl recovery on`, `sudo brutalctl recovery off`, `sudo brutalctl recovery status` |
| Adaptive receive-window pacing | off | `sudo brutalctl window on`, `sudo brutalctl window off`, `sudo brutalctl window status` |

Changes apply independently on subsequent loss decisions or pacing updates. Try window protection for high-RTT single flows with constrained receiver windows. The tool preserves window and recovery across modprobe loads using zz-brutalctl.conf and zz-brutalctl-recovery.conf under /etc/modprobe.d. Changing window migrates the legacy file to window_guard alone. Legacy redundancy and confirm_rto options are ignored. The redundancy, confirm and stats commands have been removed.

## How it works

**Brutal sends at the rate you set.** It does not probe for bandwidth like cubic or BBR. It paces packets at the configured rate, and when packets are lost it sends more so that the delivered rate stays at the target. This assumes you know the bandwidth of the path; set it too high and you only produce loss.

**It works on one side.** Brutal controls sending, and the TCP protocol on the wire is unchanged, so the other end needs nothing. Proxy users mostly download, so running it on the server alone gives most of the benefit.

**Groups.** Connections in a group share one rate as their total. Bandwidth is not divided statically: whoever is sending gets it, and a connection that uses less than its share leaves the rest to the others. Groups are formed in two ways: by a destination rule (above), or by an application that sets a group id on its sockets (below).

**Rules.** A rule maps a destination prefix to a group. Two things are needed for it to take effect, and `brutalctl` does both: the rule itself, kept by the module in `/proc/net/tcp_brutal/rules`, and a route that makes the kernel pick brutal for new connections to that prefix, the same as `ip route replace <prefix> via <gateway> congctl lock brutal proto 233` with the next hop copied from the current routing table. Routes it creates carry `proto 233`, so `ip route show proto 233` lists them and `brutalctl` never touches other routes. Use `noroute` if you manage the route yourself, for example when the destination is reached through a policy routing table. When several rules match, the longest prefix wins.

**Rules apply to new connections.** A connection joins a rule's group when it is established. Adding a rule does not affect connections that already exist; changing a rule's rate with `add` updates its group live; deleting a rule leaves its existing connections sharing the old rate until they close, while new ones no longer match.

**Locked by default.** With the route's `lock` and the rule together, applications cannot change the algorithm or the rate on those connections. An application that itself supports TCP Brutal gets `EPERM` when it tries and should simply carry on. Add the rule with `nolock` if applications should be allowed to set their own params instead.

**Do not set brutal as the system default congestion control.** A connection with no rule and no application settings runs at 1 Mbps. Applications that support TCP Brutal enable it on their own sockets, and rules cover everything else, so there is no reason to make it the default.

## For developers

### Enabling it on a socket

```python
s.setsockopt(socket.IPPROTO_TCP, TCP_CONGESTION, "brutal".encode())
```

Then set the send rate, the congestion window gain (1.5x to 2x recommended, written as 15 or 20 since the kernel has no floating point) and optionally a group:

```c
struct brutal_params
{
    u64 rate;      // Send rate in bytes per second
    u32 cwnd_gain; // CWND gain in tenths (10=1.0)
    u64 group_id;  // 0 = rate applies to this connection only (v1 behavior)
} __packed;
```

```python
TCP_BRUTAL_PARAMS = 23301

rate = 2000000 # 2 MB/s
cwnd_gain = 15
group_id = 42
brutal_params_value = struct.pack("<QIQ", rate, cwnd_gain, group_id)
conn.setsockopt(socket.IPPROTO_TCP, TCP_BRUTAL_PARAMS, brutal_params_value)
```

The 12-byte v1 struct without `group_id` is still accepted. The same option can be read back with getsockopt; a group member reports the group's rate, cwnd_gain and group_id:

```python
rate, cwnd_gain, group_id = struct.unpack("<QIQ", conn.getsockopt(socket.IPPROTO_TCP, TCP_BRUTAL_PARAMS, 20))
```

To check which module is loaded, read its version on a connection that already uses brutal. v1 modules, and plain TCP sockets, fail with `ENOPROTOOPT`:

```python
TCP_BRUTAL_VERSION = 23302

# u32: major << 16 | minor << 8 | patch
version = struct.unpack("<I", conn.getsockopt(socket.IPPROTO_TCP, TCP_BRUTAL_VERSION, 4))[0]
supports_groups = version >= 0x020000
```

### Groups

All connections that set the same non-zero `group_id`, from the same user and network namespace, share `rate` as their total. Setting params on any member updates the whole group. A group exists as long as one member is open.

A proxy server typically puts all connections of one client into one group keyed by that client's identity, so the client's bandwidth setting holds across all of its connections. TCP Brutal v1 had no groups, so it was only usable with protocols that multiplex everything into a single TCP connection; with groups, one-connection-per-stream protocols work too.

### Rules and applications

On a connection covered by a locked rule, `TCP_BRUTAL_PARAMS` returns `EPERM`, and because the route is locked, so does `setsockopt(TCP_CONGESTION, "brutal")` even though brutal is already active. Handle both: on `EPERM`, check the current algorithm with `getsockopt(TCP_CONGESTION)`, and if it is brutal, just send. [example/server.py](example/server.py) shows this.

Tools can use the rules file directly instead of `brutalctl`. Reading `/proc/net/tcp_brutal/rules` gives one rule per line as `key=value` pairs with live counters:

```
dst=203.0.113.5/32 rate=12500000 gain=20 lock=1 id=1 members=3 sent=1834021376
```

Writing accepts one command per write, with the rate in bytes per second: `add <prefix>[/<len>] rate=<bytes/s> [gain=<tenths>] [nolock]`, `del <prefix>[/<len>]` and `flush`. `add` on an existing prefix updates it in place. The route is a separate step, which is what `brutalctl` adds on top.

### Exchanging bandwidth in a proxy protocol

Brutal needs to know the bandwidth, and most TCP proxy protocols have no way for the client and server to exchange it. We suggest using the "destination address" field that every proxy protocol has: a client that supports TCP Brutal requests a connection to a special address such as `_BrutalBwExchange`, and if the server accepts, both sides exchange their bandwidth over that connection.

### Building from source

```bash
make && make load   # kernel headers required, e.g. apt install linux-headers-$(uname -r)
make -C tools       # brutalctl
```
