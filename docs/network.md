# 网络调优与回滚

[返回首页](../README.md) · [查看脚本](../scripts/ferry-net.sh)

适用于 Debian 13 x86_64 VPS。所有地区共用同一个工具。新机部署只安装 `/usr/local/sbin/ferry-net`，保留内核、网络参数和正在使用的网卡队列。工具不会主动测速、上传信息、改端口或重启服务。

## 先测原始速度

在 VPS 的 root 终端运行下面两行。它们只读当前状态，普通用户也可预览。

```bash
ferry-net check
ferry-net plan --mode both
```

在实际使用的电脑上测一次单连接下载，记下时间、速度和延迟。之后使用同一网络、协议、目标和连接数做对照。限流量的 VPS 建议使用固定大小的文件。按 1 Gbps 连续发送 10 秒，单次就可能消耗约 1.25 GB。

## 选择模式

| 模式 | 使用场景 | 试用时调整的内容 |
| --- | --- | --- |
| `tcp`（默认） | Reality、SS2022 的 TCP 连接 | 尝试使用内核自带的 BBR。提供带宽和延迟后才提高 TCP 自动调节上限 |
| `hy2` | Hysteria 2 的 QUIC 连接 | 仅将通用收发缓冲区上限提高到至少 16 MiB。不会更改 TCP 拥塞控制 |
| `both` | 同时使用以上协议 | 合并两项建议。适合先做整体试用 |

这些是系统级设置，可能影响这台 VPS 的其他服务。BBR 影响本机发送的 TCP 数据，对纯路由转发和 QUIC 连接本身没有直接作用。Hy2 模式调整的是全局套接字上限，实际使用量还取决于应用。

## 临时试用

没有带宽和延迟数据时，保留 TCP 缓冲区原值。下面的命令只试用一次，不写开机配置。

```bash
ferry-net apply --mode both
ferry-net check
```

**如果要试另一组参数，先运行 `ferry-net rollback`。** 这可以避免覆盖最初的快照。

若要调整 TCP 缓冲区，请从常用客户端测到 VPS 的往返时间。Windows 可用 `ping -n 10 服务器地址`。若目标不响应 ICMP，可在传输时用 VPS 上 `ss -tin` 显示的对应连接 RTT。目标速率应考虑家庭宽带和 VPS 套餐两端的限制。下例的 **500 Mbps、160 ms 是演示值**，请按实际情况替换。

```bash
ferry-net plan  --mode both --mbps 500 --rtt 160
ferry-net apply --mode both --mbps 500 --rtt 160
```

两项必须成对提供。`--mbps` 接受 1 至 10000 的整数，`--rtt` 接受 1 至 500 的整数毫秒。只想试公平队列时需注意，TCP 模式加 `--fq` 会一并选择 BBR，并把新队列的默认值设为 fq。工具不替换现有队列。用 `tc qdisc show` 查看实际队列。

使用新连接复测，必要时在维护窗口手动重启节点服务以更新监听套接字。重启服务会中断现有连接。可用 `ss -tin` 核实实际算法。若结果没有改善，直接回滚即可。

## 保存或回滚

| 命令 | 作用 |
| --- | --- |
| `ferry-net save` | 核对试用值后保存到 `/etc/sysctl.d/95-ferry-net.conf`，仅包含本次实改项 |
| `ferry-net rollback` | 无论是否保存都可撤销。核对文件内容并按快照恢复值，保留第三方后来设置的不同值 |
| `ferry-net check` | 查看当前状态。root 还能核对原值、目标和现值，建议重启后再查一次 |

运行中的记录在 `/var/lib/ferry-net/active`。未保存便重启，试用自然结束，此时用 `rollback` 归档过期记录。恢复失败时保留快照，可排查后重试。已手动编辑的持久化文件不会被删除，须先核对差异。回滚不会卸载已加载的内核模块，也不会重置既有连接。工具不会清空其他 sysctl 文件。

如果没有 `ferry-net` 命令，先检查 `/usr/local/sbin/ferry-net`。使用新版一键入口的机器可以用下面的命令独立补装，无需重装代理、重新生成节点或注册监控。

```bash
bash /root/ferrylite.sh --net-only
```

Windows 部署后或手动上传时，若没有这个入口文件，请先从[仓库](../install.sh)下载新版 `install.sh`，以 `/root/ferrylite.sh` 为名保存。补装会检查依赖和工具的 SHA-256，遇到同名不同内容的文件会停止。

## 计算依据

TCP 收发缓冲区目标上限取两倍带宽时延积，按 4 MiB 向上取整。保留 `tcp_rmem` 和 `tcp_wmem` 的前两项，不降低现有上限。为限制高并发时的内存压力，按系统报告的可见总内存限制本工具建议的最大值。

| 总内存 | 小于 1 GiB | 1 至不足 2 GiB | 2 至不足 3 GiB | 3 至不足 6 GiB | 6 GiB 及以上 |
| --- | --- | --- | --- | --- | --- |
| 单个方向建议上限 | 8 MiB | 16 MiB | 32 MiB | 64 MiB | 128 MiB |

参考 [tcpfit](https://github.com/Kylin010/tcpfit) 的参数估算和快照思路、[ESnet 的带宽时延积说明](https://fasterdata.es.net/host-tuning/background/)、[Google BBR 文档](https://github.com/google/bbr/blob/master/Documentation/bbr-quick-start.md)及 [Hysteria 2 性能指南](https://v2.hysteria.network/zh/docs/advanced/Performance/)。这里的取整和内存分档是本工具的保守选择。实际速率受线路、丢包、对端及套餐限制影响。
