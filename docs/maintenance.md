# 日后维护

[返回首页](../README.md)

这些命令在 VPS 的 root SSH 终端执行。

## 状态和日志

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

安装器是**新机安装器**，不是自动升级或证书续期工具。重复执行会停止，以免把共享配置的凭据覆盖。

- 更换公网 IP：客户端三个节点的 `server` 要相应更新；本配置 HY2 的 SNI 和证书指纹也必须保持匹配。
- HY2 证书自生成日起有效期 825 天；更新证书后必须同步更新客户端指纹。
- 密码、UUID、Reality 密钥更换后，要更新所有共用客户端。
- 升级 sing-box 前先备份并核对迁移文档，再验证配置；不要只改版本号而忘记校验和。

如果安装中断后留下部分文件，先检查错误和现有配置再决定如何修复，不要直接删除目录重跑。
