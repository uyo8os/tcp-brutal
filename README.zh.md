# <img src="logo.png" width="400">

TCP Brutal 是 [Hysteria](https://hysteria.network/) 的 Brutal 拥塞控制算法在 TCP 上的实现，以 Linux 内核模块的形式提供。关于 Brutal 算法本身的详细说明，请参阅 [Hysteria 文档](https://hysteria.network/zh/docs/advanced/Full-Server-Config/#_6)。

[安装和地址规则](#快速开始) · [开关速查](#brutalctl-开关速查) · [升级与回滚](RELEASE.zh.md) · [English](README.md)

## v2.0.19 默认行为

**SACK 队首恢复和动态退避保护共用一个独立开关 `recovery`，默认开启。** 新装或从旧版本升级时，未保存过该项就使用默认值。工具和已加载的模块都需要支持 v2.0.19。

```bash
sudo brutalctl recovery status  # 只查这一项
sudo brutalctl recovery off     # 关闭两项保护，恢复 v2.0.18 的超时处理
sudo brutalctl recovery on      # 重新开启并保存
```

- **SACK 队首恢复**。客户端已收到大量后续数据，但前面缺包时，应用仍要等缺口补齐。满足条件时，Brutal 限制原生重传等待时间的增长，减少视频分段长时间卡住的机会。
- **动态退避保护**。连续重传仍丢失时，只有绝大多数数据已到达、剩余缺口已判丢等条件满足，才会延长保护。随着对端静默时间增加逐步拉长间隔，静默达到 24 秒或超过第 13 次超时便不再延长。

建议在连续丢包、视频分段长时间等待时保留默认值。断网时可能增加原生重试，若线路实测卡顿或重传增加，可以单独关闭对比。它不发送冗余副本，不改变发送速率算法，不能保证提速。`copies` 为零不代表保护未开启。详见[受控试验与适用范围](bench/core19/dynamic/README.zh.md)。

切换从已有连接下一次进入丢失状态判断时生效，已安排的重传不会立即改期。关闭后仍保留 v2.0.18 的发送积压控制和 1–3 个未确认包时的[尾包保护](bench/core18/STABLE.zh.md)。

## brutalctl 开关速查

先运行 `sudo brutalctl status`，看第一行的**已加载模块版本**。以下命令在服务器上执行，已是 root 时可省略 sudo。

| 版本 | 执行 `confirm on` | 执行 `redundancy off` |
| --- | --- | --- |
| v2.0.16 | 同时开启冗余 | 同时关闭双重确认 |
| v2.0.17 起 | 只开启双重确认 | 只关闭冗余 |

**v2.0.16 无法单开双重确认。** 独立控制需要工具和已加载模块都升级到 v2.0.17 或更新版本。升级保留原来的值，之前两个都开，升级后仍会两个都开。若 DKMS 已更新但第一行仍显示旧版本，请安排维护重启，不要强制卸载正在使用的模块。

### 开启、关闭、查看

v2.0.19 新装仅开启 recovery，window、redundancy、confirm 默认关闭。开关影响本机已使用 Brutal 的新旧连接，不会自动把 BBR 或其他 TCP 连接改成 Brutal。切换无需断开连接、重启服务或修改 sysctl。

| 功能 | 开启 | 关闭 | 查看 |
| --- | --- | --- | --- |
| 队首恢复与动态退避保护（v2.0.19 起） | `brutalctl recovery on` | `brutalctl recovery off` | `brutalctl recovery status` |
| 自适应接收窗口保护 | `brutalctl window on` | `brutalctl window off` | `brutalctl window status` |
| 选择性冗余重发 | `brutalctl redundancy on` | `brutalctl redundancy off` | `brutalctl redundancy status` |
| 双重确认恢复 | `brutalctl confirm on` | `brutalctl confirm off` | `brutalctl confirm status` |

**只开双重确认**（v2.0.17 起）。从任意初始状态执行以下命令。

```bash
sudo brutalctl recovery off  # v2.0.19 之前跳过此行
sudo brutalctl window off
sudo brutalctl redundancy off
sudo brutalctl confirm on
sudo brutalctl status
```

v2.0.19 应看到如下状态，旧版没有 recovery 行。此时允许通过双重确认的超时恢复补发，普通冗余保持关闭。

```text
Feature        running    saved by brutalctl
window         off        off
redundancy     off        off
confirm        on         on
recovery       off        off
```

**关闭所有额外补发，保留窗口保护现状**。

```bash
sudo brutalctl confirm off
sudo brutalctl redundancy off
sudo brutalctl status
```

**全部关闭**。

```bash
sudo brutalctl recovery off  # v2.0.19 之前跳过此行
sudo brutalctl confirm off
sudo brutalctl redundancy off
sudo brutalctl window off
sudo brutalctl status
```

### 哪些情况值得开启

| 现象 | 建议 | 如何判断 |
| --- | --- | --- |
| 单线程慢、视频分段加载卡顿，尤其是高延迟且接收窗口受限 | 先关`redundancy` 和 `confirm` ，再执行 `brutalctl window on` | 它在后续速率更新时调整发送节奏，无法扩大客户端缓冲。对比同一视频的缓冲时间和单流速度。 |
| IPv4 队首数据反复重传仍丢失，线路有带宽余量 | 先单独试 `brutalctl redundancy on` | 只保护符合条件的重传。若额外流量增加但卡顿没改善，关闭它。 |
| 连续重传超时，历史 RACK 重排记录仍阻碍恢复 | 试上面的「只开双重确认」 | 只有两次检查都满足条件才允许超时补发。当前重排或重复确认仍可能阻止补发。 |
| 线路稳定、排队严重、带宽已满或高并发 | 先保持`redundancy` 和 `confirm` 关闭 | 一次只改一个变量，避免额外流量加重排队。 |

### 怎么知道是否生效

1. **看开关**。运行 `sudo brutalctl status`。`running` 是现在的状态，`saved by brutalctl` 是工具保存的值。`unset` 表示未保存，`unrecognized` 表示文件无法识别，工具会拒绝覆盖。
2. **看连接**。`Module references 0` 表示采样时模块引用数为零。保持客户端持续下载，同时在入口执行 `sudo ss -tin`，对照客户端 IP 和入口端口，看对应连接的拥塞控制算法是否为 `brutal`。若始终是 `bbr` 或 `cubic`，检查应用的套接字设置或下方的地址规则。引用数不等于用户数。
3. **看恢复事件**。下载前后各执行一次 `sudo brutalctl stats`，比较增量。开关为 on 只表示允许触发。没有匹配的 IPv4 重传、只开窗口保护或当前没有流量时，恢复统计可以全为 0。

| 字段 | 含义 |
| --- | --- |
| `pending` | 当前正在跟踪的连接数，`redundancy` 和 `confirm` 都关闭时清空 |
| `head_retries` / `candidates` | 跟踪逻辑观察到的原生队首重传 / 纳入保护的候选 |
| `copies` / `head_copies` | 实际补发 / 其中的队首补发 |
| `emergencies` / `rescues` | 紧急补发 / 超时补发。后者包含多种超时路径，不能单独证明双重确认成功 |
| `probes` / `stalls` | 发出的探测 / 检测到的停顿 |
| `head_dsacks` / `retreats` | 关联的重复确认信号 / 退让次数 |
| `rack_skips` / `watch_skips` | 因 RACK 保护跳过 / 未能建立跟踪 |

除 `pending` 外，以上计数从模块加载起累计，切换不会清零。实际补发不保证客户端更早收到数据，DSACK 也不能直接换算为晚到率。

### 重启和升级后怎么检查

`running` 是当前状态，`saved by brutalctl` 是保存值。`on unset` 表示当前已开启、未显式保存。切换 recovery 只写入 `/etc/modprobe.d/zz-brutalctl-recovery.conf`。切换其余三项时将这三项一起保存到 `/etc/modprobe.d/zz-brutalctl.conf`，无需另执行保存命令。正常通过 modprobe 加载时恢复，DKMS 升级保留文件。重启后再运行 `sudo brutalctl status` 对比两列。若不一致，检查其他手写的 `options brutal` 行是否冲突，以及是否绕过 modprobe 使用了 insmod。此文件只保存开关，不保存路由或限速规则。

## 快速开始

### 安装

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/uyo8os/tcp-brutal/master/scripts/install_dkms.sh)
```

该脚本会通过 DKMS 安装内核模块，并将 `brutalctl` 工具安装到 `/usr/local/bin`。需要 Linux 5.10 或更高版本。

如果使用带 flakes 的 NixOS，可以在 `flake.nix` 中加入该模块，同时也会提供 `brutalctl`：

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

### 为目标地址启用 Brutal

在**发送数据的一端**执行下面的命令。例如，如果用户从你的服务器下载文件，就应该在服务器上运行：

```bash
# 所有发往 203.0.113.5 的连接总共使用 100 Mbps，
# 无论这些连接来自哪个程序
brutalctl add 203.0.113.5/32 100
```

这里设置的是发往该目标地址的**所有连接合计速率**，通常填写接收方网络实际下载带宽。

如果当前只有一条活跃连接，它可以使用全部带宽；如果有多条连接，则会动态平衡共享。不需要上层应用提供额外支持：普通 Web 服务器、代理工具、rsync、SSH 等连接到该地址时都会自动生效。

```bash
brutalctl list                    # 查看规则，以及每条规则当前有多少连接
brutalctl add 203.0.113.5/32 50   # 修改速率；已有连接会立即使用新速率
brutalctl del 203.0.113.5/32
brutalctl flush
```

**连接只会在建立时匹配规则，因此应该先添加规则，再建立需要使用 Brutal 的连接。无需重启正在运行的程序，但程序已经建立好的连接不会应用新规则。已有规则后，如果对同一前缀再次执行 `add`，会实时修改整个连接组的速率；执行 `del` 后，新连接将不再匹配该规则，但已有连接仍会继续使用原来的速率，直到连接关闭。**

规则在重启后不会保留。如果需要持久化，请将相应的 `add` 命令加入启动脚本。

### 检查是否正常工作

可以从服务器下载文件并观察速率，也可以使用 [example](example) 中的测速程序。客户端会同时建立多条连接，并让它们作为一个连接组共享同一速率。

```bash
# 服务端，在 TCP 1234 端口监听
python server.py -p 1234

# 客户端，连接 example.com:1234
# 总下载速率设为 50 Mbps
# 使用 4 条连接（-n），持续 10 秒（-t）
python client.py -p 1234 example.com 50
```

示例程序会直接与内核模块通信，因此即使没有配置规则也能工作。**如果已经为客户端地址配置了规则，则以规则中的速率为准。**

## 工作原理

**Brutal 会按照你设置的速率发送数据。** 它不会像 CUBIC 或 BBR 那样主动探测可用带宽，而是直接按照配置的速率进行数据包 pacing。当发生丢包时，它会发送更多数据，以尽量让实际成功送达的数据速率维持在目标值。

因此 Brutal 的前提是：你大致知道路径上可用的带宽。如果把速率设得过高，只会制造额外的丢包。

**只需要部署在一端。** Brutal 控制的是发送行为，并不会改变线上传输的 TCP 协议，因此连接另一端不需要安装或支持任何东西。对于代理服务来说，大部分流量通常都是客户端下载，因此一般只在服务器端启用就能获得主要收益。

**连接组（Groups）。** 同一组中的连接共享一个总速率。带宽并不是静态地平均分给每条连接：哪条连接当前需要发送数据，就可以使用相应带宽；如果某条连接没有用完自己的部分，其余连接可以直接使用剩余带宽。

连接组有两种创建方式：

* 通过上面介绍的目标地址规则自动创建；
* 由应用程序直接为 socket 设置 group id。

**规则（Rules）。** 一条规则会把某个目标地址前缀映射到一个连接组。要让规则真正生效，需要同时完成两件事，`brutalctl` 会自动处理：

1. 将规则写入模块维护的 `/proc/net/tcp_brutal/rules`；
2. 添加一条路由，让内核在新建到该地址前缀的连接时自动选择 Brutal 拥塞控制。

对应的效果类似于：

```bash
ip route replace <prefix> via <gateway> congctl lock brutal proto 233
```

其中下一跳网关会从当前路由表中自动复制。

`brutalctl` 创建的路由都会带有 `proto 233`，因此可以通过下面的命令查看：

```bash
ip route show proto 233
```

`brutalctl` 不会修改其他路由。

如果你自行管理路由，例如目标地址通过某个策略路由表访问，可以使用 `noroute`，让 `brutalctl` 只管理规则本身。

当多条规则同时匹配时，使用**最长前缀匹配**。

**规则只对新连接生效。** 连接会在建立时加入对应规则的连接组。添加规则不会影响已经存在的连接；对已有规则再次执行 `add` 修改速率时，连接组中的已有连接会立即使用新的速率；删除规则后，已有连接仍会共享旧速率直到关闭，新连接则不再匹配该规则。

**默认锁定。** 规则默认会配合路由中的 `lock` 使用。启用锁定后，应用程序无法自行修改这些连接使用的拥塞控制算法或 Brutal 参数。

如果某个本身支持 TCP Brutal 的应用尝试设置参数，会收到 `EPERM`，此时应用应该直接继续工作即可。

如果希望允许应用程序自行设置 Brutal 参数，可以添加规则时使用 `nolock`。

**不要把 Brutal 设置成系统默认拥塞控制算法。** 对于既没有匹配规则、应用程序也没有主动设置参数的连接，Brutal 默认只会以 1 Mbps 发送。

支持 TCP Brutal 的应用程序可以自行在 socket 上启用，而普通应用可以通过规则覆盖，因此没有必要将 Brutal 设置成系统全局默认值。

## 开发者指南

### 在 socket 上启用 Brutal

```python
s.setsockopt(socket.IPPROTO_TCP, TCP_CONGESTION, "brutal".encode())
```

然后设置发送速率、拥塞窗口增益，以及可选的连接组 ID。

建议的拥塞窗口增益为 1.5x～2x。由于 Linux 内核不能直接使用浮点数，这里用十分之一为单位表示，因此 15 代表 1.5，20 代表 2.0：

```c
struct brutal_params
{
    u64 rate;       // 发送速率，单位 bytes/s
    u32 cwnd_gain;  // CWND 增益，以十分之一为单位（10 = 1.0）
    u64 group_id;   // 0 = 速率只作用于当前连接（v1 行为）
} __packed;
```

Python 示例：

```python
TCP_BRUTAL_PARAMS = 23301

rate = 2000000 # 2 MB/s
cwnd_gain = 15
group_id = 42

brutal_params_value = struct.pack("<QIQ", rate, cwnd_gain, group_id)

conn.setsockopt(
    socket.IPPROTO_TCP,
    TCP_BRUTAL_PARAMS,
    brutal_params_value
)
```

v1 使用的、不包含 `group_id` 的 12 字节结构体仍然兼容。

也可以通过 `getsockopt` 读取当前参数。对于连接组成员，返回的是整个组的 `rate`、`cwnd_gain` 和 `group_id`：

```python
rate, cwnd_gain, group_id = struct.unpack(
    "<QIQ",
    conn.getsockopt(
        socket.IPPROTO_TCP,
        TCP_BRUTAL_PARAMS,
        20
    )
)
```

如果需要检查当前加载的是哪个版本的模块，可以在一个已经使用 Brutal 的连接上读取版本号。v1 模块以及普通 TCP socket 都会返回 `ENOPROTOOPT`：

```python
TCP_BRUTAL_VERSION = 23302

# u32: major << 16 | minor << 8 | patch
version = struct.unpack(
    "<I",
    conn.getsockopt(
        socket.IPPROTO_TCP,
        TCP_BRUTAL_VERSION,
        4
    )
)[0]

supports_groups = version >= 0x020000
```

### 连接组

同一用户、同一 network namespace 中，只要多个连接设置了相同的非零 `group_id`，它们就会共同共享 `rate` 作为总带宽。

在任意一个组成员上修改参数，都会更新整个连接组。

只要组中还有至少一条连接处于打开状态，该组就会继续存在。

典型的代理服务器可以把同一客户端的所有连接放进同一个连接组，并使用该客户端的身份生成 group id。这样，无论客户端建立多少条连接，配置的带宽上限都会作用于这些连接的总和。

TCP Brutal v1 没有连接组，因此只能用于所有流量都复用在单条 TCP 连接上的协议。v2 加入连接组后，也可以很好地支持“一条流一条 TCP 连接”的协议。

### 规则与应用程序

如果连接匹配了一条锁定规则，那么设置 `TCP_BRUTAL_PARAMS` 会返回 `EPERM`。

与此同时，由于对应路由也被锁定，即使当前连接实际上已经在使用 Brutal，下面的操作同样会返回 `EPERM`：

```python
setsockopt(TCP_CONGESTION, "brutal")
```

应用程序应该同时处理这两种情况：

如果收到 `EPERM`，可以通过 `getsockopt(TCP_CONGESTION)` 检查当前拥塞控制算法。如果已经是 Brutal，就无需再做任何设置，直接发送数据即可。

[example/server.py](example/server.py) 中提供了具体示例。

工具程序也可以直接操作规则文件，而不必调用 `brutalctl`。

读取：

```text
/proc/net/tcp_brutal/rules
```

每条规则占一行，以 `key=value` 形式显示，同时包含实时统计信息：

```text
dst=203.0.113.5/32 rate=12500000 gain=20 lock=1 id=1 members=3 sent=1834021376
```

写入时，每次 write 接受一条命令，其中速率单位为 bytes/s：

```text
add <prefix>[/<len>] rate=<bytes/s> [gain=<tenths>] [nolock]
del <prefix>[/<len>]
flush
```

如果对已有前缀再次执行 `add`，会直接更新原规则。

需要注意的是，路由配置是独立的一步。`brutalctl` 除了管理这里的规则文件之外，还会自动负责添加对应路由。

### 在代理协议中交换带宽信息

Brutal 必须知道目标带宽，但大多数基于 TCP 的代理协议本身没有客户端与服务器交换带宽参数的机制。

我们建议复用几乎所有代理协议都会提供的“目标地址”字段：

支持 TCP Brutal 的客户端可以请求连接到一个特殊地址，例如：

```text
_BrutalBwExchange
```

如果服务器识别并接受这个特殊目标，双方就可以通过这条连接交换各自的带宽信息。

### 从源码编译

```bash
make && make load   # 需要安装内核头文件，例如：
                    # apt install linux-headers-$(uname -r)

make -C tools       # 编译 brutalctl
```

## 项目与历史测试

[uyo8os/tcp-brutal](https://github.com/uyo8os/tcp-brutal) 基于 TCP Brutal 2.0.2 开发，处于实验阶段。详见 [2.0.4 弱网测试](bench/WAN.zh.md)和 [2.0.3 基线](bench/README.md)。IPv4 选择性重发处于实验阶段，默认关闭。在线安装默认使用正式版并校验 SHA256。Beta 需要明确指定版本，详见[手动发布、升级和回滚](RELEASE.zh.md)。

**English: [README.md](README.md)**

[v2.0.14 断流恢复和补发诊断](bench/GUARD.zh.md)

[v2.0.13 分级退让和紧急恢复测试](bench/URGENT.zh.md) · [完整对照表](bench/urgent/summary.md)

[v2.0.12 实验版逐连接退让与交付验证](bench/BACKOFF.zh.md) · [全版本对比](bench/backoff/summary.md)

[v2.0.11 实验版接收端包级观测与实际交付](bench/ARRIVAL.zh.md) · [全版本对比](bench/arrival/summary.md)

[v2.0.10 实验版原生重传与 RACK 跟踪](bench/FOCUS.zh.md) · [全版本对比](bench/focus/summary.md)

[v2.0.9 累计 ACK、SACK 双进度检测与试用说明](bench/DUAL.zh.md) · [逐组统计](bench/dual/summary.md)

[v2.0.8 独立停顿检测与超时恢复](bench/TIMER.zh.md) · [对照数据](bench/timer/summary.md)

[v2.0.7 队首重传与接收窗口长测](bench/HEAD.zh.md) · [统计和 RACK 观测](bench/head/summary.md)

[v2.0.6 千兆长测与选择性重发](bench/LONG.zh.md) · [分组数据](bench/long/summary.md)

[v2.0.5 千兆丢包与停顿复测](bench/LOSS.zh.md) · [各组原始统计](bench/loss/summary.md)

https://github.com/user-attachments/assets/ba5f938b-265a-49a5-8b60-ce7efac0c6e2
