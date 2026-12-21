# 常见问题

[返回首页](../README.md)

## 美国买过了，香港还能用同一个脚本吗？

可以。地区不影响这三种服务端协议的安装；系统、架构、公网 IP 和开放端口才是安装条件。填写新 VPS 的公网 IPv4 和不同名称即可。

## 是不是买什么 VPS 都能用？

支持安装 Debian 13 的 x86_64 VPS，需要 root 权限、独立公网 IPv4 和以 systemd 启动的能力。缺少 curl、CA 证书或 systemd 时会自动安装。网络还必须允许这些服务的入站连接。

## 为什么已安装 systemd 仍然不能部署？

安装软件包后，当前运行的启动程序不会自动切换。用 `cat /proc/1/comm` 查看 PID 1，应显示 `systemd`。再用 `systemctl show --property=Version --value` 确认系统管理器能响应。

- 全新 VPS 缺少 `/sbin/init` 时，安装器会尝试补装 `systemd-sysv`，保留已有的启动程序。若提示重启，请确认 VPS 已配置为使用 systemd，再手动重启并重新执行部署命令。
- 普通 Docker 容器重启后仍会运行原来的入口进程。请改用以 systemd 启动的 Debian 13 VPS。
- 如果 APT 提示包冲突或需要移除其他软件包，安装器会停止。请检查系统镜像和软件源，避免强制删除启动组件。

## 三协议会自动切换吗？

不会。新配置的 `VPS` 策略组默认选择 VLESS Reality + XUDP。可手动改选 HY2 或 SS2022。客户端可能记住以前选过的节点。

## 为什么月流量和商家的账单不同？

工具无法自动读取商家账单。安装时可[补计本期已用量](deploy.md#设置月流量额度)，之后按主公网网卡估算，包含 SSH 和其他服务。请核对账期、时区、单位和计费方向。默认只计出站，双向计费应选 `sum` 并填写已计费的收发合计。约 5 秒一次的采样和商家统计延迟也会造成差异。若只有监控页不同，见 [Horizon 流量卡片](monitor.md#horizon-流量卡片)。

## Nikki 月流量卡片为何没有更新？

仅启用限额的安装会生成「月流量」提供商。先按[合并说明](deploy.md#保留原来的机场和其他-vps)检查提供商及其 Reality 节点。卡片每 5 分钟更新一次，里面的 `Quota info only` 是拒绝连接的占位项，请勿选作代理。

若三个协议同时断开，先通过 SSH 执行 `sudo ferry-quota status`。达量后 Reality 也会暂停，卡片可能显示旧值。重置后代理会自动恢复，SSH 和已安装的 Komari 不受影响。

## 面板只显示 vless，怎么启用 XUDP？

按[维护说明](maintenance.md#已有节点启用-xudp)核对加载中的节点。支持显示该标记的面板会显示 `vless / xudp`。这表示节点支持转发 UDP，实际流量还取决于应用、UDP 接管、分流规则和 VPS 的出站策略。延迟测试无法验证 UDP 是否通畅。

## HY2 不通，但 Reality 能通？

先看商家是否放行 **UDP 443**，本地网络是否限制 UDP；只放行 TCP 443 对 HY2 无效。还要核对客户端、密码、证书指纹和系统时间。切换协议是排查步骤，不保证解决所有线路问题。

## 服务器显示 active，但三个都不能用？

确认客户端 IP 是这台 VPS 的公网 IP，商家安全组和本机防火墙端口匹配；检查 `journalctl` 日志。进程 active 只说明本机服务在运行，不代表跨境网络或客户端已经连通。Reality 还需要 VPS 能访问配置中的 TLS 握手目标 `www.microsoft.com:443`。

## 没有识别到唯一公网 IPv4

核对商家控制台分配的公网 IPv4，在提示中输入，或运行 `bash /root/ferrylite.sh '你的公网IPv4' 'HK-VPS'`。如果 VPS 只有内网地址，请先确认是否拥有可独立使用的公网 IPv4 及所需端口。

## 检测到已有安装 / Existing installation found

已经找到旧服务、配置或生成文件，脚本按设计停止，防止覆盖正在使用的凭据。用维护文档中的状态/日志命令检查，不要把新机安装器当升级命令。

## 无法获取或校验 sing-box 最新稳定版怎么办？

请检查 VPS 能否访问 `api.github.com` 和 GitHub 发行包下载地址。若 GitHub 提示请求次数超限，等限额恢复后重试。若缺少 Linux amd64 发行包或 SHA-256 摘要，或重新下载后校验仍失败，请等待[官方发行页](https://github.com/SagerNet/sing-box/releases/latest)更新，保留校验步骤。

## $'\r': command not found

上传文件被编辑器改成 Windows 换行。下载仓库原始脚本，或先执行以下命令转回 LF，再运行：

```bash
sed -i 's/\r$//' /root/setup-vps-3in1.sh
```

## 住宅 IP、机场和 VPS 有什么关系？

VPS 是服务器，部署的是代理服务。住宅/机房 IP 取决于服务商分配的 IP 及目标平台识别，不由 HY2、SS2022 或 Reality 决定。自建服务器也不保证比机场快，速度取决于线路、拥塞、带宽和流量限制。

## 香港能当 GPT、Claude 出口吗？

不能把“香港能安装代理”理解为“香港受所有 AI 服务支持”。2026-11-21 核对的官方支持地区名单未包含香港；服务可用性以平台实时支持范围及账户条件为准。

- [OpenAI 支持地区](https://help.openai.com/en/articles/7947663-chatgpt-and-openai-api-supported-countries-and-territories)
- [Claude 支持地区](https://support.claude.com/en/articles/8461763-where-can-i-access-claude)

## 忘了配置文件，能从这里下载回来吗？

不能。仓库不保存私人凭据。在自己的 VPS 上下载 `/root/student-proxy.yaml`，别把它上传到 Issues、GitHub 仓库或公开订阅转换服务。
