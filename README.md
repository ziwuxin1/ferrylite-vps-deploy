# FerryLite · VPS 三协议部署手册

买好 VPS 后，用同一份脚本安装 **Hysteria2 + Shadowsocks 2022 + VLESS Reality Vision**，自动生成一份共享的 Mihomo / Clash Meta 配置。按你购买的服务器所在地区，打开对应文档即可。

支持全新 **Ubuntu 24.04 LTS 和 26.04 LTS** 的 x86_64 / AMD64 VPS。需要 systemd、独立公网 IPv4 和 root 权限。

首次导入时默认使用 **VLESS Reality + Vision + XUDP**。已安装旧版的用户可[只更新客户端](docs/maintenance.md#已有节点启用-xudp)，保留原来的密钥和服务器配置。

## 先选地区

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

## 第一次用，从这里开始

1. 商家系统选择 **Ubuntu 24.04 LTS 或 26.04 LTS（x86_64 / AMD64）**。
2. 打开[部署脚本](scripts/setup-vps-3in1.sh)下载原始文件，也可用 **Code → Download ZIP** 下载并解压。
3. 用 MobaXterm 登录 VPS，以 root 用户把脚本上传到 `/root/`。
4. 打开上方地区文档，复制部署命令，填写这台 VPS 的公网 IPv4。
5. 安装完成后，下载 VPS 上的 `/root/student-proxy.yaml`，导入 Mihomo 客户端并开启 **TUN + 规则模式**。

完整图文操作顺序见 [通用安装说明](docs/deploy.md)，遇到错误见 [常见问题](docs/faq.md)，日后管理见 [维护说明](docs/maintenance.md)。

## 三个协议和端口

| 协议 | 商家防火墙应放行 | 生成客户端的用途 |
| --- | --- | --- |
| VLESS + Reality + Vision | TCP 34443 | 默认，支持 TCP 和 UDP（XUDP） |
| Hysteria2 | UDP 443 | TCP + UDP |
| Shadowsocks 2022 | TCP 24443、UDP 24443 | TCP + UDP |

三个服务同时运行。客户端在 `VPS` 组内手动切换，已使用的配置可能会保留上次选择。VLESS 通过 TCP 连接传送 XUDP，无需开放入站 UDP 34443。

## 这个仓库存什么

只保存通用脚本和文档，没有现有 VPS 的密码、私钥、机场订阅或私人节点。每台新 VPS 安装时独立生成凭据；一份生成配置可供获授权的人共用。现有洛杉矶 IP 没有写死在脚本里。

脚本固定使用 [sing-box 1.14.4 官方发行包](https://github.com/SagerNet/sing-box/releases/tag/v1.14.4)，安装时验证 SHA-256。测试范围见 [验证记录](VALIDATION.md)。

**地区和 IP 属性由购买的 VPS 决定。** 脚本不会把机房 IP 变成住宅 IP，不会改变国家，也不包含中转线路。配置是独立使用的基础分流配置，并非 FerryLite 网页全部应用规则的副本。

生成的 `student-proxy.yaml` 包含可直接连接 VPS 的凭据，请勿将它或服务端配置上传到 GitHub。
