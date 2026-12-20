# 验证记录

## 2026-12-20 · 自动补装依赖

[Ubuntu 24.04 和 26.04 双版本测试](https://github.com/ziwuxin1/ferrylite-vps-deploy/actions/runs/50658807771)均通过。

- 在两个版本的 Ubuntu 基础容器中，确认最初没有 curl 和 systemctl。使用首页命令下载本次提交的入口，并指定测试 IP，验证 curl、CA 证书和 systemd 已就绪。容器未以 systemd 启动，安装器按预期停止，没有创建代理配置、客户端文件或服务。
- 在以 systemd 启动的虚拟机中完成三协议安装，检查服务启动、XUDP 默认配置和重复安装保护。另行模拟 APT 失败、管理器无法连接，确认不会继续部署。
- 核对首页、通用安装说明和十个地区的命令。测试未更改虚拟机的启动方式，也未执行重启。

## 2026-12-20 · 一键入口

[Ubuntu 24.04 和 26.04 安装测试](https://github.com/ziwuxin1/ferrylite-vps-deploy/actions/runs/50657673151)均通过。测试在隔离服务网络的虚拟机中执行。

- 模拟网卡同时拥有私网和公网地址，检查无参数入口自动选中唯一公网 IPv4。入口实际下载并校验固定版本的安装器，完成依赖安装、配置生成和 systemd 服务启动。
- 验证三个节点的服务器地址和默认 VLESS Reality + XUDP 设置。重复安装时，入口与原安装器都会停止。
- 在非交互环境下，多个公网地址、没有公网地址、手动传入私网地址和安装器校验失败均会停止安装。

## 2026-12-20 · Ubuntu 双版本与 VLESS XUDP

- [GitHub Actions 安装测试](https://github.com/ziwuxin1/ferrylite-vps-deploy/actions/runs/50654907462)在 Ubuntu 24.04 和 26.04 的 x86_64 虚拟机上分别通过。两组均通过 Bash 语法检查、SHA-256 校验、安装、systemd 服务启动、配置检查和重复安装保护测试。测试服务运行在独立网络命名空间中。
- 用十个地区的前缀逐一生成配置，确认节点名称与文档一致，`VPS` 组首选 VLESS Reality + XUDP，HY2 和 SS2022 均保留。完整客户端配置通过 Mihomo 1.19.35 的 `-t` 检查，服务端配置通过 sing-box 1.14.4 的 `check`。
- 在 Windows 回环地址使用临时密钥、本地 TLS 握手目标和临时端口，关闭 TUN，只测试 VLESS 节点。通过 SOCKS5 转发的 TCP 数据块（32、4096、65536 字节）和 XUDP 数据报（16、600、1200、1400、32 字节）全部原样返回。
- 上述测试覆盖安装和协议连通性。公网防火墙、跨境线路和晚高峰吞吐量需在实际环境中另行验证。

## 2026-11-21

- Bash `-n` 语法检查通过；脚本采用 LF 换行。
- 内嵌 Python 配置生成器可编译，使用合成测试 IP 和 `HK-VPS` 前缀生成三个节点；确认没有写死原洛杉矶 IP。
- sing-box 1.14.4 对生成的服务端配置执行 `check` 通过。
- 使用 sing-box 1.14.4 Windows 版作为本机服务端、Mihomo 1.19.34 作为本机客户端，三个协议各完成一次 HTTP 请求往返：HY2 PASS、SS2022 PASS、VLESS Reality PASS。
- 下载缓存中的官方 Linux amd64 包 SHA-256 与脚本固定值相同：`699a1b510aa4396b2176d32d1181920399ebf1e267835da6f3b598d0f7c24968`。
- 本轮没有登录任何新 VPS 安装；Ubuntu apt/systemd/商家防火墙的完整安装过程没有在十个地区逐一实测。协议本机测试不代表大陆到某个地区的线路测试，也不代表流媒体/AI解锁测试。
- 测试凭据、私钥和生成 YAML 不包含在仓库中。
