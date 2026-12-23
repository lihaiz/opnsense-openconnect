# os-opensslvpnclient

面向 OPNsense 的独立多实例 SSL VPN 客户端插件。它使用系统包
`openconnect` 连接 AnyConnect 兼容网关，也内置 UniSpoke，可连接华为
SecoClient / SVN 网关。

本项目是从 `opnsense-openconnect` 的定制版本演进而来，但从 `2.0.0` 起已经
是独立插件：包名、GUI、PHP 命名空间、配置节点、进程、rc.d 服务、日志和 NAT
归属全部使用 `opensslvpnclient` 命名空间。安装或升级官方 `os-openconnect`
不会覆盖本插件的文件，本插件也不依赖官方插件。

## 功能

- `VPN -> OpenSSL VPN Client` 中管理多个连接，每个实例有独立的接口、配置、
  进程、日志和重连守护。
- OpenConnect 后端支持 Cisco AnyConnect、Juniper、Pulse、GlobalProtect、F5、
  Fortinet 和 Array Networks。
- UniSpoke 后端支持华为 SecoClient / SVN 的 Legacy 和 V1 模式，随包提供
  FreeBSD amd64 二进制。
- 默认保持物理 WAN 默认路由不变，适合只消费 VPN 服务端推送路由的旁路客户端。
- 根据服务端实际推送的路由动态维护 Source NAT，不写死远端网段。
- 自动隔离遗留的重复 rc.d 脚本，避免重启后多套客户端争抢隧道和 NAT。
- 可选把隧道作为策略路由网关，为指定客户端或别名提供独立出口。
- 提供原生 FreeBSD `.pkg`、GitHub Release 安装脚本和内置升级命令。

## 环境要求

- OPNsense 26.7 / FreeBSD 15 amd64（当前发布包的目标 ABI）。
- 系统包 `openconnect`、`vpnc-scripts`。安装脚本会自动安装依赖。
- root 权限。

不需要安装官方 `os-openconnect`。如果系统里已经安装，本插件也不会覆盖它的
文件，二者可以共存。

## 安装

在 OPNsense 的 SSH 会话中执行：

```sh
fetch -o /tmp/opensslvpnclient-install.sh \
  https://github.com/lihaiz/opnsense-openconnect/releases/latest/download/install.sh
sh /tmp/opensslvpnclient-install.sh
```

安装完成后打开：

```text
VPN -> OpenSSL VPN Client
```

安装脚本会完成以下操作：

1. 下载并校验 Release 中的原生 `.pkg`。
2. 如果检测到旧版覆盖式部署，先停止旧管理器并恢复官方 `os-openconnect` 文件。
3. 安装独立的 `os-opensslvpnclient` 包。
4. 将旧 `OPNsense/openconnect` 实例迁移到
   `OPNsense/opensslvpnclient`，保留 UUID、配置和旧节点以便回滚。
5. 刷新 configd、插件模板和实例状态。

下载优先使用 FreeBSD `fetch`，遇到 GitHub 的 TLS 提前断开时自动切换到
`curl`，启用 HTTP/1.1、IPv4 和重试；包必须通过 Release 中的 SHA256 校验后
才会安装。

### 从旧版升级

旧版 `v1.x` 的配置会在首次安装 `2.0.0` 时自动迁移。迁移前的备份位于：

```text
/root/config.xml.bak-before-opensslvpnclient
/root/config.xml.bak-opensslvpnclient-<时间戳>
/root/opensslvpnclient-migration-backup
```

旧插件目录中的文件也会保留，方便回滚。迁移只复制实例配置，不会删除旧节点。

## 升级

安装 `2.0.0` 或更高版本后，可以直接执行：

```sh
opensslvpnclient-update
```

指定版本：

```sh
VERSION=2.0.2 opensslvpnclient-update
```

也可以继续使用 Release 的 `install.sh`，效果相同。升级会保留配置文件、实例
UUID 和 VPN 凭据，不会重新创建实例。

## 实例配置

在 `VPN -> OpenSSL VPN Client` 添加实例：

| 字段 | 说明 |
| --- | --- |
| VPN Server | 主机名或 IP，可带非标准端口，例如 `vpn.example.com:6443` |
| Username / Password | VPN 登录凭据，保存在本机 `config.xml` |
| Interface id | 可选，例如 `ocvpn1`；留空会按实例顺序自动分配 |
| Protocol | OpenConnect 协议或 `Huawei SecoClient (UniSpoke)` |
| Group Name | OpenConnect 认证组，未填时默认 `all` |
| Use as gateway interface | 只有需要策略路由时才勾选 |

华为 SVN 网关通常使用自签名证书；如果连接时报证书名称不匹配，勾选
`Skip TLS certificate verification`。

保存后点击 Apply，管理器会启动所有已启用实例。每个实例的重连间隔最长 60 秒，
重连成功后会重新计算 NAT，无需手工点击一次按钮。

## 推送到远端网段

实际行为分两种：

- 不勾选 `Use as gateway interface`：这是普通 VPN 客户端，只接收服务端推送的
  路由、动态 Source NAT 和防火墙策略。物理 WAN 默认路由保持不变。
- 勾选 `Use as gateway interface`：插件把隧道暴露给 OPNsense 网关模型，可以
  给防火墙规则指定隧道网关或使用 `route-to (ocvpnN ?)`。同时会增加一条
  `any` 目的地址的 Source NAT，避免策略路由流量带着 LAN 源地址进入隧道后被
  服务端丢弃。

策略路由规则不要无条件推送所有流量，除非 VPN 服务端明确允许该行为。只对指定
别名或网段设置 `route-to`，例如：

```text
Interface: LAN
Source: <ic>
Destination: ! <PRIVATE_NETS>
Gateway: OPENCONNECT HOME_GW
```

规则保存后确认：

```sh
pfctl -sr | grep 'route-to (ocvpn1 ?)'
pfctl -sn | grep ocvpn1
```

## NAT 和路由

插件只维护自己拥有的 NAT 规则，UUID 前缀为 `osvpn-`，描述包含：

```text
LAN to remote via OpenSSL VPN client tunnel ocvpnN MASQ
LAN to internet via OpenSSL VPN client tunnel ocvpnN MASQ
```

用户自己创建的 NAT 规则不会被修改或删除。NAT 目的网段来自
`netstat -rn -f inet` 中实际指向隧道接口的路由，因此 VPN 服务端更换推送网段后
会自动更新。

## 重复 rc.d 脚本

FreeBSD 启动时会执行 `/usr/local/etc/rc.d` 中每个带有 `# PROVIDE:` 的可执行
脚本。旧版调试留下的
`opnsense-opensslvpnclient.bak-...`、`.bak2` 等副本会在重启时再启动一套客户端，
导致隧道、默认路由和 NAT 互相覆盖。

管理器只隔离本插件自己的重复脚本，不碰官方 `opnsense-openconnect`：

```text
/usr/local/etc/rc.d.disabled-opensslvpnclient-backups/
```

文件只会被移动，不会被删除。安装旧版时留下的官方插件重复脚本由安装脚本移入
同一隔离目录。

## 验证

```sh
# 进程、实例和状态
/usr/local/opnsense/scripts/OPNsense/Opensslvpnclient/run_instances.py status

# 隧道地址和接口
ifconfig ocvpn1

# VPN 服务端实际推送的路由
netstat -rn -f inet | grep ocvpn1

# 动态 NAT
pfctl -sn | grep ocvpn1

# 远端网段连通性
ping -c 4 192.168.31.254

# 插件的配置、服务和文件归属
pkg info os-opensslvpnclient
service opnsense-opensslvpnclient status
```

如果需要证明某个客户端的实际出口，请在来源主机上执行 `ping`、`curl` 或
`traceroute`，并同时观察 OPNsense 的 `pfctl -vsr` 状态。仅看到 pf 规则或计数器
不能等同于客户端主机级验证。

## 配置文件和数据

```text
/usr/local/etc/opensslvpnclient/        # 每个实例的私有配置和凭据
/var/run/opensslvpnclient.<iface>.log  # 实例日志
/var/run/opensslvpnclient.pid           # 聚合服务 PID
/conf/config.xml                        # 实例和 NAT 的持久配置
```

凭据会出现在 OPNsense 配置中。不要提交 `config.xml`、备份或日志到公开仓库，
也不要把 VPN 密码写进 README、CI 或 issue。

## 从源码构建

构建必须在 FreeBSD/OPNsense 兼容环境执行。仓库提供原生包构建脚本：

```sh
VERSION=2.0.2 sh scripts/build_native_pkg.sh
```

生成的文件在 `dist/`：

```text
os-opensslvpnclient-2.0.2.pkg
os-opensslvpnclient-2.0.2.pkg.sha256
install.sh
pkg-version.txt
version.json
```

也可以在本地运行纯逻辑回归测试：

```sh
python3 -m unittest discover -s tests -v
```

## 代码结构

```text
ports/security/opensslvpnclient/  # OPNsense 插件打包源
scripts/build_native_pkg.sh        # FreeBSD 原生包构建
scripts/install.sh                 # Release 引导安装
scripts/update.sh                  # opensslvpnclient-update 实现
tests/                             # 配置、迁移、NAT、隔离和打包测试
```

## 许可证

本项目的许可证见 [LICENSE](LICENSE)。内置 UniSpoke 的第三方声明和 MIT 文本
见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
