# 日后维护

[返回首页](../README.md)

## 已有节点启用 XUDP

如果之前已用本仓库的 sing-box 1.14.4 脚本部署，且 Reality 的 TCP 连接正常，只需更新客户端，保留服务端和防火墙设置。

1. 备份正在使用的客户端配置。在 Nikki 中进入「编辑器」，选择实际使用的源文件。若由订阅生成，修改订阅来源以免下次更新时丢失。
2. 在目标 `type: vless` 节点内把原有 `udp: false` 改为 `udp: true`，再加入 `packet-encoding: xudp`。如已有同名字段，直接修改，避免重复。下列片段与 `type` 同级。

   ```yaml
   network: tcp
   udp: true
   packet-encoding: xudp
   flow: xtls-rprx-vision
   ```

3. 保留原节点名、端口、UUID 和 Reality 参数，检查配置后保存并应用。选择该节点，确认面板显示的 UDP 能力，再用需要 UDP 的应用验证收发。

已有客户端和 VPS 上的 YAML 副本不会自动同步。如果仍要分发旧文件，记得同步修改。需要回退时恢复备份即可。

## 查看月流量

在已启用限额的 VPS 上执行 `sudo ferry-quota status`，查看计费网卡、计费方向、本期已用量、总额度、剩余字节数、是否达量和下次重置时间。

Nikki 的「月流量」卡片每 5 分钟经这台 VPS 的 Reality 节点刷新。达量后该节点暂停，卡片可能保留上次的数值。此时通过 SSH 查询本机状态即可。若怀疑计量或查询服务异常，执行 `systemctl status ferrylite-quota.timer ferrylite-usage.service --no-pager`。

本期累计值保存在 `/var/lib/ferrylite-quota/state.json`，请保留该文件。重启和[补同步监控](monitor.md#补同步与故障恢复)都会保留用量，不会重复补计。到所选时区（VPS 本地或 UTC）的重置日零点，用量清零，因达量而停止的代理自动恢复。

## 状态和日志

以下命令在 VPS 的 root SSH 终端执行。

```bash
systemctl status student-proxy --no-pager
journalctl -u student-proxy -n 80 --no-pager
```

## 校验配置、重启

编辑后先校验，成功才重启：

```bash
/usr/local/lib/student-proxy/sing-box check -c /etc/student-proxy/config.json && systemctl restart student-proxy
```

## 文件在哪里

| 用途 | 路径 |
| --- | --- |
| 客户端共享配置（含密码） | `/root/student-proxy.yaml` |
| 服务端配置（含凭据） | `/etc/student-proxy/config.json` |
| HY2 证书与私钥 | `/etc/student-proxy/hy2-cert.pem`、`hy2-key.pem` |
| 服务定义 | `/etc/systemd/system/student-proxy.service` |
| 程序 | `/usr/local/lib/student-proxy/sing-box` |

备份上述私人配置时，只保存在自己的安全存储里；不要提交到这个文档仓库。

## 更换 IP、证书、密码或升级

安装器仅在新机部署时查询 sing-box 最新稳定版。检测到已有安装时会停止，保留当前程序和凭据。已部署的 VPS 不会自动升级或续期证书。

- 更换公网 IP：客户端三个节点的 `server` 要相应更新；本配置 HY2 的 SNI 和证书指纹也必须保持匹配。
- HY2 证书自生成日起有效期 825 天；更新证书后必须同步更新客户端指纹。
- 密码、UUID、Reality 密钥更换后，要更新所有共用客户端。
- 手动升级 sing-box 前先备份程序和配置，核对迁移文档，校验新发行包的 SHA-256，用新版本检查配置后再重启服务。

如果安装中断后留下部分文件，先检查错误和现有配置再决定如何修复，不要直接删除目录重跑。
