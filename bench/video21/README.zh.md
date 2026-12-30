# 视频分段短测（本地，未发布）

Debian 13，6.12.122+deb13-cloud-amd64，QEMU WHPX，每台 1 vCPU / 2 GiB。
单条 TCP 连接逐次请求 6 段，每段 6,250,000 字节，对应 25 Mbps 视频的 2 秒。缓冲超过 4 秒后暂停请求。
普通线路 RTT 100 ms、随机丢包 1%，劣质线路 RTT 180 ms、突发模型约 5%，瓶颈均为 270 Mbps，系统默认套接字缓冲。
wide 另测 1 Gbps、200 ms RTT 和大缓冲。配置速率看文件名最后一列，单位 Mbps。
两组 netem 种子 10211、10009。虚拟机有重叠运行，同种子不保证丢在相同序号上，短测不支持因果或显著性结论。

运行 python3 report.py 可复算 logs 数据。Mbps = 300 Mbit / 六次请求耗时之和，含首字节等待，不含播放器主动空闲。
idle_ms 累加请求内首字节以后至少 200 ms 的读间隔，stall_ms 仅计播放缓冲耗尽后的额外等待。
不是 YouTube 客户端统计，也未模拟 CDN、ABR、代理、多连接或 QUIC。

- v21 为 v2.0.21，beta 为 v2.0.22-beta.1，仅做对照。
- video 为放宽早期重传条件的实验（从 v21 用 patch -p0 < /bench/rejected.patch），8 组有 7 组吞吐较低，放弃。
  fixed 单测在 RTT 200 ms 下屏蔽 512 包中前 10 包，持续 1550/2250/3200/4500 ms。恢复等待有好有坏。
- fast 为 v21 删除发送队列末尾 128 KiB 额外限速的实验。只对照默认缓冲、800 Mbps。

复测时在独立 Debian 构建容器中准备内核、匹配头文件和 bench/core18/build.sh 使用的工具。
将本目录放在 /bench，各算法的源码树分别放在 /v21、/fast 等目录，使用 LF。
运行 bash /bench/build.sh v21 fast，把 /lab/kernel 和 /lab/image 分别复制为 kernel 与 v21.img、fast.img（同一镜像可按 alg 加载）。
固定丢包测试先构建 v21 和 video，再执行 bash /bench/fixed.sh 生成 /lab/fixed，复制为 fixed.img。
Windows 下将 QEMU 放在 q2，点加载 run.ps1 后执行 Invoke-VideoTrial fast poor 10211 800 等。

800 Mbps 两种子算术均值，v21 → fast。普通线路 70.96 → 73.01 Mbps，首段 1176 → 1107 ms。劣质线路 35.40 → 37.67 Mbps，首段 2231 → 2335 ms，idle 481 → 1312 ms。均未发生播放中断。劣质线路的长读间隔仍需关注，不能据此判定真实播放改善。
