# 常见问题

[返回首页](../README.md)

## 美国买过了，香港还能用同一个脚本吗？

可以。地区不影响这三种服务端协议的安装；系统、架构、公网 IP 和开放端口才是安装条件。填写新 VPS 的公网 IPv4 和不同名称即可。

## 是不是买什么 VPS 都能用？

不是。当前只适配 Ubuntu 24.04 x86_64，有 root 权限和独立公网 IPv4。网络还必须允许这些服务的入站连接；不保证所有机房从大陆都可达。

## 三协议会自动切换吗？

不会。这版生成 `select` 策略组，默认 HY2，用户手动选择 SS2022 或 Reality。三个服务同时运行并不等于客户端自动故障切换。

## HY2 不通，但 Reality 能通？

先看商家是否放行 **UDP 443**，本地网络是否限制 UDP；只放行 TCP 443 对 HY2 无效。还要核对客户端、密码、证书指纹和系统时间。切换协议是排查步骤，不保证解决所有线路问题。

## 服务器显示 active，但三个都不能用？

确认客户端 IP 是这台 VPS 的公网 IP，商家安全组和本机防火墙端口匹配；检查 `journalctl` 日志。进程 active 只说明本机服务在运行，不代表跨境网络或客户端已经连通。Reality 还需要 VPS 能访问配置中的 TLS 握手目标 `www.microsoft.com:443`。

## Existing installation found

已经找到旧服务、配置或生成文件，脚本按设计停止，防止覆盖正在使用的凭据。用维护文档中的状态/日志命令检查，不要把新机安装器当升级命令。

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
