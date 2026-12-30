# 发布、安装和回滚

## 发布前

先将工作流和新版安装脚本合并到默认分支。仓库需要启用 Actions，发布任务需要写入仓库内容的权限。一键安装地址读取 master 上的脚本。仅在其他分支推送标签不会更新此地址。

## 两种触发方式

- 在 GitHub 的 **Actions → Build release → Run workflow** 选定要发布的分支，填写完整标签。测试通过后工作流会为该提交创建标签。已有标签必须指向同一个提交。
- 或在目标提交上创建标签后推送，例如 `git tag v2.0.12-beta.1` 和 `git push origin v2.0.12-beta.1`。普通分支推送只运行检查。

数字部分必须等于 `brutal.h` 中的版本。以下标签是示例，不代表已发布。

| 标签 | GitHub Release | DKMS 版本 | 默认安装 |
| --- | --- | --- | --- |
| v2.0.12-beta.1 | Pre-release | 2.0.12-beta.1 | 需显式指定 |
| v2.0.12 | 正式版 | 2.0.12 | 从 releases/latest 获取 |

Beta 序号从 1 开始，不带前导零。同一版本按 beta.2、beta.10、正式版的顺序升级。内核模块内置版本仍为数字部分，可用 `dkms status` 区分渠道。已有 Release 不覆盖，修正代码后请使用新标签。

工作流先测试安装脚本，再打包一次。Ubuntu 22.04 的 5.15、Debian 12 的 6.1、Debian 13 的 6.12 三组 amd64 头文件均需编译通过，同时编译 brutalctl。发布任务重新校验同一份包，再上传 `tcp-brutal.dkms.tar.gz` 和 `hashes.txt`。编译检查不覆盖模块加载、签名、全部内核版本或真实流量。

## Linux 服务器操作

下载并审阅脚本。以下命令按需单独执行，版本必须在本 Fork 中有对应发布附件。

```bash
curl -fsSL https://raw.githubusercontent.com/uyo8os/tcp-brutal/master/scripts/install_dkms.sh -o install_dkms.sh

# 安装或升级到最新正式版
sudo bash install_dkms.sh install
sudo bash install_dkms.sh upgrade

# 首次安装指定 Beta，或从更早版本升级到它
sudo bash install_dkms.sh install --version v2.0.12-beta.1
sudo bash install_dkms.sh upgrade --version v2.0.12-beta.1

# 从 Beta 升到正式版，或从正式版退回指定 Beta
sudo bash install_dkms.sh upgrade --version v2.0.12
sudo bash install_dkms.sh rollback --version v2.0.12-beta.1
sudo bash install_dkms.sh check
```

### Debian 缺少内核头文件时

安装、升级和回滚需要当前运行内核的头文件。Debian 使用默认包管理器时，脚本先检查 `/lib/modules/$(uname -r)/build/Makefile`。缺少文件时会刷新 APT 索引，优先安装与当前内核完全匹配的头文件、`build-essential` 和 `dkms`。如果刷新失败，请先检查网络和软件源。

当旧内核的头文件已下架，脚本会检查同架构、同类型的新版内核和头文件。支持 Debian 的 amd64 和 arm64 标准及 cloud 内核。比如 `6.12.121+deb13-cloud-amd64` 对应 `linux-image-cloud-amd64` 和 `linux-headers-cloud-amd64`。

- 看到 `Upgrade kernel and install headers? [y/N]` 后，输入 `y` 或 `yes` 才会安装新内核及配套依赖。回车、拒绝或非交互执行都不会升级内核，退出码为 65。自定义内核请向供应商获取对应头文件。
- 新内核和头文件就绪后，安装脚本以 75 退出，**不会自动重启**。请安排维护时间，手动启动到提示的内核。再次执行前用 `uname -r` 核对版本，然后重新运行原安装、升级或回滚命令，保留原参数。
- 新内核已就绪但机器仍在运行旧内核时，脚本会提示手动重启。查询状态、加载、卸载模块和删除软件不会触发内核升级询问。

安装后检查：

```
dkms status
lsmod | grep brutal
cat /proc/sys/net/ipv4/tcp_available_congestion_control
```

升级不会自动降级。回滚必须明确指定较低版本。线上安装先从同一 Release 读取 SHA256 并比对包内容，再检查包名和版本。缺失、重复、错误的校验值都会中止安装。SHA256 能发现文件损坏，不能独立验证发布者身份。离线包可用 `install --local ./dkms.tar.gz --sha256 <可信的64位十六进制摘要>`，省略摘要仅适用于可信本地包。

切换前需确保当前内核头文件可用，停止占用 brutal 的服务，并保留原版本安装包。脚本会先试编译，模块忙时会停止。切换阶段会移除旧版 DKMS 注册并为当前运行内核安装目标版本。DKMS 安装或加载失败后不会自动恢复，请检查构建日志与模块签名，必要时从保留的可信本地包重新安装。多版本并存时脚本会停止，避免误删。
