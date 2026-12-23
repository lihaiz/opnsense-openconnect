# OPNsense OpenConnect Multi-Instance Client

A generic multi-instance OpenConnect / SSL VPN client add-on for OPNsense.
It keeps the native OPNsense GUI workflow, while allowing several OpenConnect
connections to run in parallel with independent interfaces, PID files, logs,
and dynamic Source NAT based on the routes each VPN server actually pushes.

## Features

- GUI-managed multiple OpenConnect instances.
- Two protocol backends:
  - **OpenConnect** — Cisco AnyConnect, Juniper, Pulse, GlobalProtect, F5,
    Fortinet, and Array.
  - **UniSpoke** (`secoclient`) — Huawei SecoClient / SVN SSL VPN, supporting
    both the **Legacy** and **V1** UniVPN protocols with native TUN mode.
- Independent tunnel interface names and runtime files per instance.
- Preserves the physical WAN default route (split tunnel friendly).
- Generates Source NAT from the routes actually pushed by each server.
- No hardcoded VPN endpoint, credential, interface, LAN network, or remote
  subnet in the source tree.
- Dashboard Services status understands multi-instance operation: the service
  is running when at least one configured instance is online.
- Reconciles duplicate, orphaned and stale sessions after reboot or an
  interrupted restart by verifying exact process identities, not PID files.
- Preserves user-created firewall/NAT rules; only rules carrying this
  plugin's UUID or description are managed.
- Quarantines duplicate `rc.d` copies left behind by manual debugging. FreeBSD
  boots every executable script in `/usr/local/etc/rc.d` that has a
  `# PROVIDE:` line, and `rc.subr` skips only the exact suffixes `.bak` and
  `.orig`. Timestamped backups such as `opnsense-openconnect.bak-2026...` and
  `opnsense-openconnect.bak2` therefore started a second set of clients on
  every reboot, fighting over the tunnel, the default route and the NAT rules.
  Such files are moved to `/usr/local/etc/rc.d.disabled-openconnect-backups`,
  never deleted.
- Refreshes Source NAT after every supervised reconnect, so a session that
  re-establishes on its own does not leave the remote LAN unreachable.
- Optional policy routing: leave **Use as gateway interface** off for a plain
  VPN client that only consumes the routes pushed by the server. Tick it on the
  instance in `Services -> OpenConnect` when selected clients must be routed
  into the tunnel by firewall policy. The choice is stored on the instance, so
  it survives configuration saves and reconnects; the plugin then exposes the
  tunnel to the OPNsense gateway model and adds a Source NAT rule for `any`
  destination. Policy-routed traffic otherwise leaves with the LAN source
  address, which the VPN server drops, so the tunnel is up while every
  policy-routed client stays offline.

### UniSpoke backend (Huawei SecoClient / SVN)

This package bundles
[UniSpoke](https://github.com/NixaVulpi/UniSpoke), a standalone Go client that
implements both the **Legacy** and **V1** UniVPN protocols and creates its own
TUN adapter. Select `Huawei SecoClient (UniSpoke)` as the protocol for such a
gateway; mode and transport auto-detect, and can be forced per instance when a
gateway is misjudged.

Huawei SVN gateways almost always present a self-signed, SAN-less device
certificate (CN like `LOCAL-xxxxxxxxxxxx`), so TLS verification fails with
`x509: certificate is not valid for any names`. For such a gateway, open the
instance and tick **Skip TLS certificate verification** (the `allowinsecure`
field); for UniSpoke this maps to `-insecure` and is required, not optional.

## Installation

### One-command install (recommended)

On the OPNsense target, as root:

```sh
fetch -o /tmp/opnsense-openconnect-install.sh https://github.com/lihaiz/opnsense-openconnect/releases/download/v1.2.6/opnsense-openconnect-v1.2.6-install.sh
sh /tmp/opnsense-openconnect-install.sh
```

or with `curl`:

```sh
curl -fsSL -o /tmp/opnsense-openconnect-install.sh https://github.com/lihaiz/opnsense-openconnect/releases/download/v1.2.6/opnsense-openconnect-v1.2.6-install.sh
sh /tmp/opnsense-openconnect-install.sh
```

The installer is self-contained: it installs the package dependencies
(`os-openconnect`, `openconnect`, `vpnc-scripts`), copies the custom scripts and
the bundled `unispoke` FreeBSD binary, prepares `/conf/config.xml`, reloads
configd, and starts the manager. You do not need to download or unpack anything
else.

### Verify the download (optional)

```sh
sha256 /tmp/opnsense-openconnect-install.sh
# Compare with the checksum published on the v1.2.6 GitHub release.
```

### Build from source (alternative)

```sh
git clone https://github.com/lihaiz/opnsense-openconnect.git
cd opnsense-openconnect
python3 build.py --one-file
sh dist/opnsense-openconnect-install.sh
```

or copy the `pkg/` directory to the target and run `sh pkg/install.sh`.

Then add instances in `Services -> OpenConnect`. Source NAT is generated
automatically after each connection establishes and pushed routes appear.

## Verification

```sh
/usr/local/opnsense/scripts/OPNsense/Openconnect/run_instances.py status
pfctl -sn | grep 'nat on ocvpn'
```

## Security notes

- VPN credentials are entered in the OPNsense GUI and stored in that device's
  configuration; do not commit configuration backups to this repository.
- The installer does not create VPN instances or NAT rules by itself.
- Dynamic NAT is skipped when no local IPv4 network can be detected.

## 中文说明

把本机上跑通的 "OpenConnect (AnyConnect/SSL VPN) 客户端多实例" 方案打包，方便移植到
其它 OPNsense 机器。本方案是对官方单实例插件 os-openconnect 的重度定制版。

## 能力
- GUI: Services -> OpenConnect 里可增删多个实例，每个实例独立
  server / user / password / authgroup / 接口名(interface) / 协议。
- 两种协议后端：
  - **OpenConnect**：Cisco AnyConnect、Juniper、Pulse、GlobalProtect、F5、
    Fortinet、Array。
  - **UniSpoke**（协议选项 `secoclient`）：Huawei SecoClient / SVN SSL VPN，
    同时支持华为 UniVPN 的 **Legacy** 与 **V1** 两种协议，自带原生 TUN 模式。
    华为 SVN 网关（含老式 Legacy 与 V1）请选 `Huawei SecoClient (UniSpoke)`，
    mode/transport 自动探测，需要时可逐实例强制指定。
    > 华为 SVN 网关几乎都下发自签名、无 SAN 的设备证书（CN 形如
    `LOCAL-xxxxxxxxxxxx`），因此 TLS 校验会报 `x509: certificate is not valid for
    any names`。这种网关必须勾选实例里的 **Skip TLS certificate verification**
    （`allowinsecure` 字段）；对 UniSpoke 它对应 `-insecure`，是必选项，不是可选项。
- 每个实例用**自己的接口名**，由 vpnc-instance.sh 把内核分配的 tunN 改名成该接口名，
  让 pf/NAT 能识别接口（UniSpoke 后端直接按该接口名创建 TUN，无需改名）。
- 启动脚本**保留物理 WAN 默认路由**，所以 mihomo 翻墙、百度直连都不受影响（split tunnel）。
- **NAT 是动态的**：run_instances.py 每次启停后，从 netstat -rn -f inet 读取每个隧道接口
  当前承载的远端网段（即 VPN 服务端实际推送的路由），据此生成/更新 Source NAT
  （Firewall -> Source NAT，OPNsense.Firewall.Filter.snatrules.rule；源=内网网段，
  目的=推送网段，接口=对应隧道接口）。**不写死任何远端网段**，换任意实例/服务端都会自动生效。
- run_instances.py 内置 cleanup_legacy()：开机/每次启停都会清掉官方单实例遗留
  (run.sh 守护、tun30000/ocvpn0 空壳接口、旧 openconnect.pid/log)。
- **重复 rc.d 脚本会被隔离**：FreeBSD 开机时 `/etc/rc` 会执行
  `/usr/local/etc/rc.d` 下**每个**带 `# PROVIDE:` 且可执行的脚本，而 rc.subr 只跳过
  精确后缀 `.bak` / `.orig`。调试时手工留下的
  `opnsense-openconnect.bak-2026...`、`opnsense-openconnect.bak2` 这类副本因此每次
  重启都会再起一套客户端，互相抢隧道接口、默认路由和 NAT 规则 —— 这正是
  “重启后 VPN 连上但访问不到远端”的根因。安装器和每次管理动作都会把这类文件移到
  `/usr/local/etc/rc.d.disabled-openconnect-backups`，**只移动、不删除**。
- **自动重连后会重新刷新 Source NAT**：runner 自行重连成功后会调用
  `run_instances.py nat` 重新按当前推送路由生成 NAT，避免隧道恢复后远端网段
  仍不可达、必须手动点一次按钮才通。
- **可选策略路由出网**：纯 VPN 客户端只需接收服务端推送的路由，保持实例里的
  **Use as gateway interface** 不勾选即可。需要把指定客户端按防火墙策略送进隧道时，
  在 `Services -> OpenConnect` 编辑实例并勾选它；开关保存在实例记录中，保存配置、
  重连和重启后都不会丢失。启用后插件才会把隧道暴露给 OPNsense 网关模型，并额外
  生成一条目的为 `any` 的 Source NAT。否则策略路由的流量仍以 `192.168.30.x`
  源地址进入隧道，会被 VPN 服务端丢弃 —— 表现为“隧道已连接、规则也命中，但客户端
  完全上不了网”。该规则只在启用网关接口时才生成，不影响未做策略路由的部署。
- 主页 Services 状态支持多实例：只要任一实例在线就显示 running；状态来自
  `/var/run/openconnect.pid` 聚合 PID 文件，全部停止时该文件自动删除。

## 依赖（目标机需先装）
- 官方插件 os-openconnect（提供 GUI 骨架 + version + rc.d + actions 的包归属）
- openconnect（隧道二进制）
- vpnc-scripts（vpnc-script）
  安装: pkg install os-openconnect openconnect vpnc-scripts
  或 GUI: System -> Firmware -> Plugins 搜 openconnect。

> UniSpoke 二进制（华为 SecoClient/SVN 后端）已随本包内置（`pkg/bin/unispoke`，
> FreeBSD amd64），安装时自动放到 `/usr/local/sbin/unispoke`，无需单独安装。

## 本包内容
- pkg/custom/  真正生效的定制文件（覆盖到目标机对应路径）
  - run_instances.py    多实例管理器（start/stop/restart/status/sync + cleanup_legacy + 动态 NAT）
  - run-instance.sh     daemon 包装，导出 OC_IFACE
  - run-unispoke.sh     UniSpoke 后端 daemon 包装（密码走 UNISPOKE_PASSWORD 环境变量）
  - vpnc-instance.sh    openconnect 的 --script，做 tunN->interface 改名 + 保留 WAN 默认路由
  - rc.d/opnsense-openconnect   启动入口
  - actions_openconnect.conf    configd action（GUI 按钮 / API 调用）
  - inc/openconnect.inc         OPNsense 服务注册（Services 状态使用聚合 PID）
  - templates/...               rc.conf.d 开关模板
  - GUI: instances.volt, dialogInstance.xml, forms/instances.xml（实例增删改查界面）
- pkg/bin/unispoke     内置的 UniSpoke FreeBSD amd64 二进制（华为 SecoClient/SVN 后端）
- pkg/config/  参考片段（说明文件，安装器不写入实例/NAT）
- install.sh   一键：拷 custom 文件 -> 准备 config -> configd 重载 -> 启动
- pkg/apply_config.py  通用安装器：不写任何实例/NAT/网段（LAN 网段自动识别）

## 安装步骤（目标机 root，SSH）

### 一键安装（推荐）

在 OPNsense 上以 root 执行下面任一条命令即可。安装脚本是自包含的：会自动安装依赖
（os-openconnect、openconnect、vpnc-scripts）、拷贝定制脚本、准备 /conf/config.xml、
重载 configd 并启动，无需手动传包。

fetch（FreeBSD 原生）：

```sh
fetch -o /tmp/opnsense-openconnect-install.sh https://github.com/lihaiz/opnsense-openconnect/releases/download/v1.2.6/opnsense-openconnect-v1.2.6-install.sh
sh /tmp/opnsense-openconnect-install.sh
```

或 curl：

```sh
curl -fsSL -o /tmp/opnsense-openconnect-install.sh https://github.com/lihaiz/opnsense-openconnect/releases/download/v1.2.6/opnsense-openconnect-v1.2.6-install.sh
sh /tmp/opnsense-openconnect-install.sh
```

安装前校验下载文件（可选）：

```sh
sha256 /tmp/opnsense-openconnect-install.sh
# 与 v1.2.6 GitHub Release 页面公布的校验值比较。
```

### 从源码安装（备选）

```sh
git clone https://github.com/lihaiz/opnsense-openconnect.git
cd opnsense-openconnect
python3 build.py --one-file
sh dist/opnsense-openconnect-install.sh
```

或把 `pkg/` 目录拷到目标机后执行：`sh pkg/install.sh`。

### 添加实例并验证

1. 在 GUI 的 Services -> OpenConnect 添加实例（server/user/password/interface/协议）。
   Source NAT 会自动按该实例推送的路由生成，无需手写网段。
2. 验证：
   - `/usr/local/opnsense/scripts/OPNsense/Openconnect/run_instances.py status`
   - `ifconfig <interface>` 有隧道 IP
   - `pfctl -sn | grep <interface>` 能看到动态生成的 NAT 规则

## 移植注意事项（务必按目标机实际改）
- **LAN 网段**：无需手动设置。run_instances.py 的 _lan_net() 会从 config.xml 的 <interfaces>/<lan> 自动识别本机内网段。
- **接口名**：FreeBSD 接口组名不能以数字结尾，改名靠 vpnc-instance.sh 完成；每个实例单独命名。
- **authgroup**：ocserv 需要指定认证组。多实例连同同一 ocserv 通常受并发限制（常=1），
  多实例请用不同用户名。
- 只改了脚本/配置，不改 openconnect 二进制（用系统 pkg 提供的）。
