# 通用安装说明

[返回首页](../README.md)

## 安装前

选择全新 Ubuntu 24.04 LTS 或 26.04 LTS 的 x86_64 VPS，确认有 root 权限、独立公网 IPv4，能访问 Ubuntu 软件源和 GitHub。IPv6-only、ARM 和共享公网 IP 的机器不适用。无需购买域名。

如果已有旧版 Reality 节点，按[维护说明](maintenance.md#已有节点启用-xudp)更新客户端即可。

MobaXterm 登录后，终端中可运行 `whoami`，应显示 `root`。脚本有系统和旧安装检查：发现不兼容系统、端口占用或现有安装会停止，不会自动删除重装。

## 在线一键部署

登录目标 VPS 的 root 终端，执行一行命令。入口文件保存为 `/root/ferrylite.sh`，如果此前有同名文件，请换一个文件名。

```bash
(command -v curl >/dev/null && test -s /etc/ssl/certs/ca-certificates.crt || (apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove --no-install-recommends curl ca-certificates)) && curl -qfsSL --proto '=https' https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/main/install.sh -o /root/ferrylite.sh && bash /root/ferrylite.sh
```

命令先检查 curl 和 CA 证书，缺少时通过 APT 安装，再下载[入口](../install.sh)。要先检查代码，可在浏览器里查看入口和[安装器](../scripts/setup-vps-3in1.sh)，或去掉结尾的 `&& bash /root/ferrylite.sh` 只准备下载工具和入口文件。

在线部署和手动上传都会自动补装缺少的 systemd。安装器会确认 systemd 已作为 PID 1 运行且能响应，再写入代理配置。如果提示需要重启，请确认 VPS 支持以 systemd 启动，手动重启后重跑原命令。脚本不会自动重启或替换其他启动程序。详见[常见问题](faq.md#为什么已安装-systemd-仍然不能部署)。

入口从本机网卡挑选唯一可用的公网 IPv4，不发送查询到外部 IP 检测网站。未找到或有多个公网地址时，脚本会询问公网 IPv4。非交互环境遇到这种情况会退出。

下载入口后可按需选择下列一种运行方式。手动指定时将 `你的公网IPv4` 替换为 VPS 的实际地址。

| 目的 | 命令 |
| --- | --- |
| 自动选择 IP，默认节点前缀为 `VPS` | `bash /root/ferrylite.sh` |
| 自动选择 IP，自定义节点前缀 | `bash /root/ferrylite.sh auto HK-VPS` |
| 指定 IP 和节点前缀 | `bash /root/ferrylite.sh '你的公网IPv4' 'HK-VPS'` |

入口通过 HTTPS 下载指定提交的三协议安装器并比对内置 SHA-256。校验失败时安装器不会运行。

## sing-box 版本和校验

在线安装和手动上传脚本都会在每次新机部署时查询 [SagerNet/sing-box 的最新稳定版](https://api.github.com/repos/SagerNet/sing-box/releases/latest)，排除草稿和预发布版。安装器只下载该版本的 `sing-box-<版本号>-linux-amd64.tar.gz`，解压前核对 GitHub 为这个文件提供的 SHA-256。若查询失败、缺少对应文件或摘要、校验不通过，安装会停止，不会回退到旧版。

## 手动上传方式

从仓库下载 `scripts/setup-vps-3in1.sh`，或使用 **Code → Download ZIP** 后解压。

连接 VPS，在 MobaXterm 左侧 SFTP 文件栏进入 `/root/`，把 `setup-vps-3in1.sh` 拖进去。

如需校验下载内容，在解压后的仓库根目录执行 `sha256sum -c SHA256SUMS`，确认脚本校验通过。

### 运行上传的脚本

把下面的 `你的公网IPv4` 换成这台 VPS 的公网 IPv4，第二个参数是节点名字前缀：

```bash
bash /root/setup-vps-3in1.sh '你的公网IPv4' 'HK-VPS'
```

也可以不带参数运行 `bash /root/setup-vps-3in1.sh`，按提示填写 IP，此时节点名称前缀为 `VPS`。

脚本会安装依赖、下载并验证 sing-box、生成随机密码/UUID/Reality 密钥和 HY2 证书、检查配置并创建开机启动服务。HY2 使用自签证书及客户端指纹固定，不是关闭证书检查。

## 放行端口

| 协议 | 端口 | 传输 |
| --- | --- | --- |
| HY2 | 443 | UDP |
| SS2022 | 24443 | TCP + UDP |
| VLESS Reality + XUDP | 34443 | TCP |

XUDP 把应用的 UDP 数据报封装在 VLESS 连接中。入站只需 TCP 34443，VPS 的出站策略需允许对应的 UDP 目标。

若 Ubuntu UFW 已启用，脚本会增加上述放行规则；不会自动启用 UFW，不会修改商家控制台安全组或其他防火墙。SSH 端口保持原设置。

## 安装完成后

看到 `INSTALLATION COMPLETE`，在 MobaXterm 左侧刷新 `/root/`，下载 `student-proxy.yaml`。

- 一份共享配置可给获授权的使用者导入，无需每人单独部署。
- 客户端使用支持这三个协议和证书指纹的 Mihomo / Clash Meta 内核。
- 以管理员权限启动客户端并开启 **TUN + 规则模式**。
- `VPS` 组默认选择 `Reality-XUDP`，可切换到 HY2 或 SS2022。`P4` 组可在 VPS 和直连之间选择。
- 生成的基础规则让局域网直连、中国域名/IP直连，其余默认走 VPS；P4/AI 有基础规则，不是网页完整版规则。

## 保留原来的机场和其他 VPS

直接导入并启用新 YAML 会切换到这份配置，不会自动和机场订阅合并。

要同时保留机场、美国、香港等出口：把新 YAML 的 `proxies:` 下三个完整节点加入你正在维护的配置，再把节点名加入目标策略组。可使用 FerryLite 的 YAML 编辑功能处理现有配置；名称要保持唯一。不要仅改名字后继续使用另一台机器的 IP/密码。

如果使用海外模式，继续使用 FerryLite 的海外分流设置；本脚本生成的独立 YAML 是国内客户端基础方案。

## 出口地区

在香港服务器部署，默认出口就是该香港服务器自己的公网出口；美国同理。没有香港→美国链式代理或任何隐藏中转。实际 IP 地区/住宅属性由服务商和平台数据库决定，脚本不改变这些属性。
