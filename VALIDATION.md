# 验证记录 · 2026-11-21

- Bash `-n` 语法检查通过；脚本采用 LF 换行。
- 内嵌 Python 配置生成器可编译，使用合成测试 IP 和 `HK-VPS` 前缀生成三个节点；确认没有写死原洛杉矶 IP。
- sing-box 1.14.4 对生成的服务端配置执行 `check` 通过。
- 使用 sing-box 1.14.4 Windows 版作为本机服务端、Mihomo 1.19.34 作为本机客户端，三个协议各完成一次 HTTP 请求往返：HY2 PASS、SS2022 PASS、VLESS Reality PASS。
- 下载缓存中的官方 Linux amd64 包 SHA-256 与脚本固定值相同：`699a1b510aa4396b2176d32d1181920399ebf1e267835da6f3b598d0f7c24968`。
- 本轮没有登录任何新 VPS 安装；Ubuntu apt/systemd/商家防火墙的完整安装过程没有在十个地区逐一实测。协议本机测试不代表大陆到某个地区的线路测试，也不代表流媒体/AI解锁测试。
- 测试凭据、私钥和生成 YAML 不包含在仓库中。
