# FerryLite · VPS 三协议部署手册

## 从 Windows 部署并自动同步到 Komari

如果你管理 [monitor.ferrylite.cc](https://monitor.ferrylite.cc/)，可从个人电脑直接部署新 VPS。Windows 需要 Python 3.11 或更新版本和 OpenSSH 客户端。无需固定管理服务器，也无需修改 Komari 的 Docker 容器。

在完整仓库的根目录打开 PowerShell，运行以下命令。

```powershell
python scripts/windows_deploy.py
```

首次使用时，在不回显的提示中粘贴一次 Komari 管理员 API 密钥。验证后由 Windows DPAPI 按当前用户加密保存。选 `1` 部署新机，填写连接信息、月额度和重置日。工具通过 SSH 安装代理，读取新机的实际额度，自动写入 Komari 并回读核对。新 VPS 只收到自己的探针凭据。

已有单文件便携包时，运行 `python FerryLite-Komari.pyz` 即可。详见[首次设置、补同步和其他部署方式](docs/monitor.md)。如果只需要本机限额和 Nikki 流量卡片，请使用下方普通安装。

## 一键部署

这条命令在新 VPS 上执行，不向 Komari 注册节点或上报数据。

用 root 登录全新 **Ubuntu 24.04 LTS 或 26.04 LTS** 的 x86_64 VPS，确认有独立公网 IPv4，复制下面一行。缺少 curl、CA 证书或 systemd 时会自动安装。

```bash
(command -v curl >/dev/null && test -s /etc/ssl/certs/ca-certificates.crt || (apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove --no-install-recommends curl ca-certificates)) && curl -qfsSL --proto '=https' https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/main/install.sh -o /root/ferrylite.sh && bash /root/ferrylite.sh
```

若提示 systemd 尚未启动，请先确认 VPS 支持以 systemd 启动，再手动重启并重新执行同一行。脚本不会自动重启。普通容器请看[常见问题](docs/faq.md#为什么已安装-systemd-仍然不能部署)。

[一键入口](install.sh)自动选择网卡上唯一的公网 IPv4。无法确定时，按提示填写商家提供的地址。入口校验并运行指定提交的安装器。每次新机部署都会下载 [sing-box 官方最新稳定版](https://github.com/SagerNet/sing-box/releases/latest)，生成密钥和配置，启动服务并设置开机自启。已有安装不会自动升级。

1. 确认商家安全组放行 **TCP 34443、UDP 443、TCP 和 UDP 24443**，保留 SSH 端口。
2. 看到 `INSTALLATION COMPLETE` 后，通过 SFTP 下载 **`/root/student-proxy.yaml`**，妥善保管其中的凭据。
3. 新配置默认选用 **VLESS Reality + Vision + XUDP**，也可切换到 HY2 或 SS2022。已有 Nikki 配置时按[合并说明](docs/deploy.md#保留原来的机场和其他-vps)添加节点，避免覆盖原来的分流。

已有旧版 Reality 节点可[只更新客户端](docs/maintenance.md#已有节点启用-xudp)。需要指定 IP、手动上传或想先检查脚本时，见[通用安装说明](docs/deploy.md)。

## 每月流量额度

交互安装时，按提示填写**月额度**（如 `500GB`、`1.5TB` 或 `1TiB`）和**每月重置日**（1 至 31）。输入 `0` 可关闭限额，跳过重置日。默认统计主公网网卡的全部出站流量。达到额度后只暂停三协议代理，保留 SSH 和已安装的 Komari，重置后自动恢复代理。

启用限额后，在 Nikki 的「代理提供商」中查看「月流量」卡片，或登录 VPS 执行 `sudo ferry-quota status`。详见[计量方式和参数](docs/deploy.md#设置月流量额度)。

已通过普通安装启用限额的 VPS，可在 Windows 上运行 `python scripts/windows_deploy.py --sync-only` 补同步。已有 Linux 管理机也可继续使用 `ferry-deploy VPS_IP`。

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

只保存通用脚本和文档，没有现有 VPS 的密码、私钥、机场订阅或私人节点。每台新 VPS 安装时独立生成凭据；一份生成配置可供获授权的人共用。现有洛杉矶 IP 没有写死在脚本里。

在线安装和手动上传脚本都会跳过预发布版，按 GitHub 提供的 SHA-256 校验发行包。无法确认版本或校验失败时会停止安装。测试范围见[验证记录](VALIDATION.md)。

**地区和 IP 属性由购买的 VPS 决定。** 脚本不会把机房 IP 变成住宅 IP，不会改变国家，也不包含中转线路。配置是独立使用的基础分流配置，并非 FerryLite 网页全部应用规则的副本。

生成的 `student-proxy.yaml` 包含可直接连接 VPS 的凭据，请勿将它或服务端配置上传到 GitHub。
