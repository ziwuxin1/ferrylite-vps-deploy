# 🇭🇰 香港 VPS · 一次部署三个协议

[返回地区目录](../../README.md) · [详细安装步骤](../deploy.md)

用于香港出口。GPT、Claude 的支持地区列表没有香港，香港节点不能代替美国节点用于所有 AI 服务；请按服务实际支持范围使用。

## 1. 买好服务器

- 系统：**Ubuntu 24.04 LTS 或 26.04 LTS**。
- 架构：**x86_64 / AMD64**；这份脚本不支持 ARM。
- 有独立公网 IPv4、root SSH 权限；使用全新服务器。
- 商家安全组放行：**UDP 443、TCP/UDP 24443、TCP 34443**。保留原来的 SSH 端口。

## 2. 一键部署

在这台新 VPS 的 root 终端执行下面一行。脚本自动识别公网 IPv4，节点前缀为 `HK-VPS`。

```bash
(command -v curl >/dev/null && test -s /etc/ssl/certs/ca-certificates.crt || (apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove --no-install-recommends curl ca-certificates)) && curl -qfsSL --proto '=https' https://raw.githubusercontent.com/ziwuxin1/ferrylite-vps-deploy/main/install.sh -o /root/ferrylite.sh && bash /root/ferrylite.sh auto HK-VPS
```

命令会自动补装缺少的 curl 和 systemd。若提示需要重启，请确认 VPS 支持 systemd，手动重启后再执行同一行。若提示填写地址，请输入商家提供的公网 IPv4。需要手动上传或指定 IP 时，参见[通用安装说明](../deploy.md)。

## 3. 确认安装结果

等出现 `INSTALLATION COMPLETE` 后，安装才完成。安装会下载依赖及 sing-box，需要 VPS 能访问 Ubuntu 软件源和 GitHub。

## 4. 下载、导入

在 MobaXterm 左侧找到 `/root/student-proxy.yaml`，下载到自己电脑，在 Mihomo / Clash Meta 客户端导入。打开 **TUN**，选择 **规则模式**。

生成的三个节点：

- `HK-VPS-Reality-XUDP`
- `HK-VPS-HY2-TCP+UDP`
- `HK-VPS-SS2022-TCP+UDP`

首次导入默认选择 VLESS Reality + XUDP，可在 `VPS` 组手动切换到 HY2 或 SS2022。三个节点出口都是这台香港 VPS，切协议不会改变出口地区。

如需和原来的机场、美国 VPS 同时使用，请按 [合并节点说明](../deploy.md#保留原来的机场和其他-vps) 把这三个节点加入现有配置。

## 5. 核对服务

```bash
systemctl is-active student-proxy
```

应返回 `active`。这仅表示服务器进程正常；还要从实际使用的电脑测试连接。安装或连接失败查看 [常见问题](../faq.md)，不要反复重装覆盖配置。
