# 通用安装说明

[返回首页](../README.md)

## 安装前

选择全新的 Debian 13 系统，架构为 x86_64，确认有 root 权限、独立公网 IPv4，能访问系统软件源和 GitHub。IPv6-only、ARM 和共享公网 IP 的机器不适用。无需购买域名。

如果已有旧版 Reality 节点，按[维护说明](maintenance.md#已有节点启用-xudp)更新客户端即可。

安装器遇到不兼容系统、端口占用或现有安装会停止，保留已有配置。下面两种入口任选一种。

所有新装方式都会将通用套接字和 TCP 收发缓冲区上限提高到至少 64 MiB，并保存到 `/etc/sysctl.d/90-ferrylite-tcp.conf`。已有节点可[单独补设](network.md)，无需修改 YAML。使用旧版 ZIP 或便携包部署新机前，请更新安装包。

一键入口还会安装 [ferry-net](network.md)。单独上传三协议脚本时不会附带这个工具，之后可以用 `--net-only` 补装。

## 在 Windows 上双击部署

在 GitHub 选择 **Code → Download ZIP** 并完整解压。电脑上需要 Python 3.11 或更新版本和 Windows OpenSSH 客户端。双击仓库根目录的 [`FerryLite-Komari.cmd`](../FerryLite-Komari.cmd)，或在该目录的 PowerShell 中运行 `python scripts/windows_deploy.py --deploy`。

首次使用时输入自己的 Komari 域名和管理员 API 密钥。每次新装填写 VPS 连接信息、节点前缀、非零月额度和重置日，确认本期已用量和计费时区，再通过 SSH 登录。安装成功后自动注册探针、同步并回读额度。详见[监控设置](monitor.md)。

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
| 每月 1.5 TB 出站流量，15 日重置 | `bash /root/ferrylite.sh auto HK-VPS 1.5TB 15` |
| 每月 1.5 TB 双向合计，15 日重置 | `bash /root/ferrylite.sh auto HK-VPS 1.5TB 15 sum` |
| 关闭限额，跳过重置日和监控接入 | `bash /root/ferrylite.sh auto HK-VPS 0` |
| 只做本地限额，不接入监控 | `bash /root/ferrylite.sh --local-only auto HK-VPS 1.5TB 15` |
| 已安装带限额的代理，仅补同步 | `bash /root/ferrylite.sh --sync-only HK-VPS` |

入口通过 HTTPS 下载指定提交的三协议安装器并比对内置 SHA-256。校验失败时安装器不会运行。

## 设置月流量额度

在 VPS 上交互安装时，脚本会询问未指定的月额度和重置日。启用限额且由脚本询问重置日时，还会提示填写本期已用量和时区。已在命令中指定重置日时，这两项默认用 `0` 和 `local`，也可通过环境变量指定。

1. **每月流量额度**（第三个参数）。可填 `500GB`、`1.5TB`、`500GiB` 或 `1TiB`。只填数字时按十进制 GB 计算，如 `500` 等同于 `500GB`。填 `0` 关闭限额，无需填写重置日。
2. **每月重置日**（第四个参数）。填 1 至 31，按计费时区当天零点重置。若当月没有这一天，VPS 顺延至下月 1 日零点。
3. **计费方向**（第五个参数，可选）。默认 `up` 只计出站（TX），`sum` 合计入站和出站（RX + TX）。
4. **本期已用量**（`FERRY_USED`）。默认 `0`。重装系统时，按商家后台填写当前账期已计费的流量，可用上述四种单位，必须小于额度。双向计费填收发合计。安装器只在首期把这笔用量记入 TX 一次，下期清零。
5. **计费时区**（`FERRY_QUOTA_TZ`）。`local` 跟随 VPS 本地时区。商家按 UTC 结算时建议选 `UTC`，不受夏令时影响，也不会更改系统时区。

例如在完整仓库根目录执行以下命令，设置每月 1.5 TB 出站额度，UTC 每月 15 日零点重置，本期已用 18.5 GB。使用在线入口时，把 `install.sh` 换成 `/root/ferrylite.sh`。

```bash
FERRY_USED=18.5GB FERRY_QUOTA_TZ=UTC bash install.sh auto MyNode 1.5TB 15 up
```

非交互安装未传额度时不限量，传入非零额度时必须同时指定重置日。工具无法自动读取商家账单，只能从填写的已用量起算，约每 5 秒采样一次主公网网卡。SSH 和其他服务也会计入，请为采样误差预留余量。

达到额度后，系统仅停止 `student-proxy`，同时暂停三个协议。SSH 和已安装的 Komari 继续运行。下个周期重置后，因达量暂停的代理会自动恢复。用 `sudo ferry-quota status` 可[查看计量状态](maintenance.md#查看月流量)。

### 私有监控

通过在线一键入口启用非零额度后，代理安装完成时会提示输入 Komari 域名。直接回车即可跳过。若要同步，请确认 VPS 可信并核对域名，再输入管理员 API 密钥。密钥输入时不回显。Windows 上保存的密钥不会自动传给 VPS。

非交互安装可通过[私有凭据](monitor.md)提供域名和密钥。未提供凭据时仅启用本机限额。加 `--local-only` 可跳过全部监控操作，即使已预置凭据也会跳过。如需同步探针和额度，同时保留原主题配置，请设置 [`FERRY_HORIZON=0`](monitor.md#horizon-流量卡片)。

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

若 UFW 已启用，脚本会增加上述放行规则；不会自动启用 UFW，不会修改商家控制台安全组或其他防火墙。SSH 端口保持原设置。

## 安装完成后

等待代理安装及所选监控步骤结束后，在 MobaXterm 左侧刷新 `/root/`，下载 `student-proxy.yaml`。

- 一份共享配置可给获授权的使用者导入，无需每人单独部署。
- 客户端使用支持这三个协议和证书指纹的 Mihomo / Clash Meta 内核。
- 以管理员权限启动客户端并开启 **TUN + 规则模式**。
- `VPS` 组默认选择 `Reality-XUDP`，可切换到 HY2 或 SS2022。`P4` 组可在 VPS 和直连之间选择。
- 生成的基础规则让局域网直连、中国域名/IP直连，其余默认走 VPS；P4/AI 有基础规则，不是网页完整版规则。

## 保留原来的机场和其他 VPS

直接导入并启用新 YAML 会切换到这份配置，不会自动和机场订阅合并。

要同时保留机场、美国、香港等出口：把新 YAML 的 `proxies:` 下三个完整节点加入你正在维护的配置，再把节点名加入目标策略组。可使用 FerryLite 的 YAML 编辑功能处理现有配置；名称要保持唯一。不要仅改名字后继续使用另一台机器的 IP/密码。

启用限额后，如需保留 Nikki 月流量卡片，请一并合并 `proxy-providers:` 下对应的「节点前缀 · 月流量」条目。保留完整的 `header`、`url`、`path` 和 `proxy`。若修改了 Reality 节点名，请同步修改该条目的 `proxy`，使它指向**同一台 VPS** 的 Reality 节点。卡片每 5 分钟经该节点查询 VPS 的回环地址 `127.0.0.1:39119`，无需对公网开放这个端口。

月流量提供商只含一个用于展示的 `reject` 占位项。**不要将它选作代理出口**。若现有策略组使用 `include-all-providers: true`，请改用 `use` 显式列出实际机场，排除月流量提供商，以免流量被拒绝。

如果使用海外模式，继续使用 FerryLite 的海外分流设置；本脚本生成的独立 YAML 是国内客户端基础方案。

## 出口地区

在香港服务器部署，默认出口就是该香港服务器自己的公网出口；美国同理。没有香港→美国链式代理或任何隐藏中转。实际 IP 地区/住宅属性由服务商和平台数据库决定，脚本不改变这些属性。
