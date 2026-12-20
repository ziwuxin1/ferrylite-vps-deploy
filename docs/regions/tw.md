# 🇹🇼 台湾 VPS · 一次部署三个协议

[返回地区目录](../../README.md) · [详细安装步骤](../deploy.md)

用于台湾出口及台湾影音。影音解锁取决于平台对具体 IP 的识别；交易平台的地区要求以账户和平台规则为准。

## 1. 买好服务器

- 系统：**Ubuntu 24.04 LTS 或 26.04 LTS**。
- 架构：**x86_64 / AMD64**；这份脚本不支持 ARM。
- 有独立公网 IPv4、root SSH 权限；使用全新服务器。
- 商家安全组放行：**UDP 443、TCP/UDP 24443、TCP 34443**。保留原来的 SSH 端口。

## 2. 上传脚本

从仓库下载 [setup-vps-3in1.sh](../../scripts/setup-vps-3in1.sh)，在 MobaXterm 左侧文件栏上传到 VPS 的 `/root/`。

## 3. 复制执行

在 **VPS 的 root 终端**运行下面两行。提示后填写这台台湾 VPS 的公网 IPv4：

```bash
read -r -p 'VPS public IPv4: ' VPS_IP
bash /root/setup-vps-3in1.sh "$VPS_IP" 'TW-VPS'
```

等出现 `INSTALLATION COMPLETE` 后，安装才完成。安装会下载依赖及 sing-box，需要 VPS 能访问 Ubuntu 软件源和 GitHub。

## 4. 下载、导入

在 MobaXterm 左侧找到 `/root/student-proxy.yaml`，下载到自己电脑，在 Mihomo / Clash Meta 客户端导入。打开 **TUN**，选择 **规则模式**。

生成的三个节点：

- `TW-VPS-Reality-XUDP`
- `TW-VPS-HY2-TCP+UDP`
- `TW-VPS-SS2022-TCP+UDP`

首次导入默认选择 VLESS Reality + XUDP，可在 `VPS` 组手动切换到 HY2 或 SS2022。三个节点出口都是这台台湾 VPS，切协议不会改变出口地区。

如需和原来的机场、美国 VPS 同时使用，请按 [合并节点说明](../deploy.md#保留原来的机场和其他-vps) 把这三个节点加入现有配置。

## 5. 核对服务

```bash
systemctl is-active student-proxy
```

应返回 `active`。这仅表示服务器进程正常；还要从实际使用的电脑测试连接。安装或连接失败查看 [常见问题](../faq.md)，不要反复重装覆盖配置。
