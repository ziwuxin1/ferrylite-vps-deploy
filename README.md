# FerryLite · VPS 三协议部署手册

部署全新 **Debian 13（x86_64）** VPS，需要独立公网 IPv4 和 root 登录权限。以下两种方式任选一种。

## Windows 一键部署（推荐）

1. 准备 Python 3.11 或更新版本和 Windows OpenSSH 客户端。在 GitHub 点 **Code → Download ZIP**，完整解压，双击根目录中的 [`FerryLite-Komari.cmd`](FerryLite-Komari.cmd)。
2. 首次输入自己的 Komari 域名和管理员 API 密钥。验证后，Windows 按当前用户加密保存。换电脑或 Windows 账户后，重新设置一次即可。
3. 填写 VPS 公网 IPv4、SSH 端口、节点前缀、月额度和重置日，确认本期已用量和计费时区。核对 SSH 主机指纹并登录后，工具自动安装代理、注册节点、核对额度并安装探针。

管理员密钥留在电脑上，新 VPS 只收到自己的探针凭据。部署完成即可关闭电脑。详见[首次设置和补同步](docs/monitor.md)。

## 一键部署

直接在 VPS 上操作时，用 root 登录并执行下面一行。缺少 curl、CA 证书或 systemd 时会自动安装。

```bash
(command -v curl >/dev/null && test -s /etc/ssl/certs/ca-certificates.crt || (apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove --no-install-recommends curl ca-certificates)) && curl -qfsSL --proto '=https' https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/main/install.sh -o /root/ferrylite.sh && bash /root/ferrylite.sh
```

启用月额度后，代理安装结束时可输入 Komari 域名和 API 密钥完成同步。**只在可信 VPS 上输入管理密钥**。在域名提示处直接回车可跳过。已预置[两份私有凭据](docs/monitor.md)时会自动同步。

若提示 systemd 尚未启动，请先确认 VPS 支持以 systemd 启动，再手动重启并重新执行同一行。脚本不会自动重启。普通容器请看[常见问题](docs/faq.md#为什么已安装-systemd-仍然不能部署)。

[一键入口](install.sh)自动选择网卡上唯一的公网 IPv4。无法确定时，按提示填写商家提供的地址。入口校验并运行指定提交的安装器。每次新机部署都会下载 [sing-box 官方最新稳定版](https://github.com/SagerNet/sing-box/releases/latest)，生成密钥和配置，启动服务并设置开机自启。已有安装不会自动升级。

1. 确认商家安全组放行 **TCP 34443、UDP 443、TCP 和 UDP 24443**，保留 SSH 端口。
2. 安装和所选的监控步骤完成后，通过 SFTP 下载 **`/root/student-proxy.yaml`**，妥善保管其中的凭据。
3. 新配置默认选用 **VLESS Reality + Vision + XUDP**，也可切换到 HY2 或 SS2022。已有 Nikki 配置时按[合并说明](docs/deploy.md#保留原来的机场和其他-vps)添加节点，避免覆盖原来的分流。

已有旧版 Reality 节点可[只更新客户端](docs/maintenance.md#已有节点启用-xudp)。需要指定 IP、手动上传或想先检查脚本时，见[通用安装说明](docs/deploy.md)。

## TCP 缓冲区与可选调优

新装会把通用套接字和 TCP 收发缓冲区的四项上限提高到至少 **64 MiB**，立即生效并在重启时加载。保留更高的上限、原有拥塞控制和队列。已有 Debian 13 节点可用新版 `bash install.sh --buffers-only` 单独补设，**无需重新生成或导入 YAML**。

一键部署另附 `ferry-net`。用 `ferry-net check` 查看现状，用 `ferry-net plan --mode both` 预览可选调整。详见[核对配置、补设与回滚](docs/network.md)。

新装统一使用 Debian 13。已部署的 Ubuntu 24.04 和 26.04 LTS 节点可继续补同步监控，无需为此重装。

## 每月流量额度

按商家账期填写**月额度**（如 `1.5TB`）、**每月重置日**（1 至 31）和时区。新机本期已用量可留空。重装系统后，填入商家显示的本期已用量（如 `18.5GB`），只补计一次。之后默认累计主公网网卡的出站流量。达量只暂停三协议代理，重置后自动恢复。直接在 VPS 上安装时，月额度填 `0` 可跳过限额和监控。

启用限额后，在 Nikki 的「代理提供商」中查看「月流量」卡片，或登录 VPS 执行 `sudo ferry-quota status`。详见[计量方式和参数](docs/deploy.md#设置月流量额度)。

同步 Komari 时，探针可执行后台已有的 ICMP 任务。使用公开的 Horizon 监控页时，工具默认更新本节点的流量卡片。可用 `FERRY_HORIZON=0` 跳过主题修改，详见[卡片与探针设置](docs/monitor.md#horizon-流量卡片)。

已安装且已启用限额时，可按[原部署方式补同步](docs/monitor.md#补同步与故障恢复)，无需重装代理。

## 按地区命名

通用命令默认使用 `VPS` 前缀。下面各地区的命令会给节点加上不同的名称前缀，便于同时管理多台服务器。

| 国家 / 地区 | 节点名称前缀 |
| --- | --- |
| 🇺🇸 [美国](docs/regions/us.md) | `US-VPS` |
| 🇭🇰 [香港](docs/regions/hk.md) | `HK-VPS` |
| 🇯🇵 [日本](docs/regions/jp.md) | `JP-VPS` |
| 🇸🇬 [新加坡](docs/regions/sg.md) | `SG-VPS` |
| 🇹🇼 [台湾](docs/regions/tw.md) | `TW-VPS` |
| 🇰🇷 [韩国](docs/regions/kr.md) | `KR-VPS` |
| 🇩🇪 [德国](docs/regions/de.md) | `DE-VPS` |
| 🇬🇧 [英国](docs/regions/uk.md) | `UK-VPS` |
| 🇨🇦 [加拿大](docs/regions/ca.md) | `CA-VPS` |
| 🇦🇺 [澳大利亚](docs/regions/au.md) | `AU-VPS` |

遇到错误见[常见问题](docs/faq.md)，日后管理见[维护说明](docs/maintenance.md)。

## 三个协议和端口

| 协议 | 商家防火墙应放行 | 生成客户端的用途 |
| --- | --- | --- |
| VLESS + Reality + Vision | TCP 34443 | 默认，支持 TCP 和 UDP（XUDP） |
| Hysteria2 | UDP 443 | TCP + UDP |
| Shadowsocks 2022 | TCP 24443、UDP 24443 | TCP + UDP |

三个服务同时运行。客户端在 `VPS` 组内手动切换，已使用的配置可能会保留上次选择。VLESS 通过 TCP 连接传送 XUDP，无需开放入站 UDP 34443。

## 这个仓库存什么

仓库仅提供通用脚本、测试和文档。每台新 VPS 安装时独立生成凭据。请勿把私有配置、密码、密钥或订阅地址提交到仓库。

在线安装和手动上传脚本都会跳过预发布版，按 GitHub 提供的 SHA-256 校验发行包。无法确认版本或校验失败时会停止安装。测试范围见[验证记录](VALIDATION.md)。

**地区和 IP 属性由购买的 VPS 决定。** 脚本不会把机房 IP 变成住宅 IP，不会改变国家，也不包含中转线路。配置是独立使用的基础分流配置，并非 FerryLite 网页全部应用规则的副本。

生成的 `student-proxy.yaml` 包含可直接连接 VPS 的凭据，请勿将它或服务端配置上传到 GitHub。
