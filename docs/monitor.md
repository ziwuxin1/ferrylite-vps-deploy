# 新 VPS 自动接入 Komari

安装器读取 VPS 生效的月额度和计费方向，写入 Komari 后回读核对，并配置探针的计费网卡和重置日。公开的 Horizon 站点还会自动更新本节点的流量卡片。部署完成后，Windows 电脑可以关机。

## 准备自己的监控站

使用支持 HTTPS 的 Komari 站点，确保部署电脑和新 VPS 都能连接。以下步骤按 Komari 1.6.2 验证。

1. 登录自己的监控站，在「账号与安全 → 登录认证」页底部找到 **API 密钥**。已有密钥请直接沿用。若为空，点击「生成」，复制并保存。
2. 核对监控站域名，再在部署工具的不回显提示中粘贴密钥。自动发现密钥和单个探针令牌无法更新流量限额。

管理员 API 密钥有后台管理权限，请勿写入命令行、仓库、聊天、安装包或客户端 YAML。

## 在 Windows 上一键部署

1. 准备 Python 3.11 或更新版本和 Windows OpenSSH 客户端。在 GitHub 选择 **Code → Download ZIP**，完整解压后，双击根目录的 [`FerryLite-Komari.cmd`](../FerryLite-Komari.cmd)。无需另找启动文件或自行打包。
2. 首次运行时输入监控站域名和管理员 API 密钥。工具验证连接后，用 Windows DPAPI 按当前用户加密保存。换电脑或 Windows 用户后，首次部署需重新设置。
3. 新装时输入公网 IPv4、SSH 端口（默认 `22`）、节点前缀（默认 `VPS`）、非零月额度（如 `1.5TB`）和重置日（如 `15`），按提示确认[本期已用量和时区](deploy.md#设置月流量额度)。首次连接时对照商家控制台核实 SSH 主机指纹，并以 root 登录。
4. 工具自动部署代理、注册节点、同步额度并安装探针。管理员密钥留在电脑上。新 VPS 只收到自己的探针凭据。
5. 从新 VPS 安全下载 `/root/student-proxy.yaml`。合并到 Nikki 时请一并复制月流量提供商，详见[合并方式](deploy.md#保留原来的机场和其他-vps)。

也可在仓库根目录用 PowerShell 运行以下命令。

| 操作 | 命令 |
| --- | --- |
| 部署新机，默认只计出站流量 | `python scripts/windows_deploy.py --deploy` |
| 补计本期已用的 18.5 GB，按 UTC 重置 | `python scripts/windows_deploy.py --deploy --used 18.5GB --utc` |
| 新机按收发双向合计 | `python scripts/windows_deploy.py --deploy --mode sum` |
| 单独设置或更换监控站和密钥 | `python scripts/windows_deploy.py --setup` |
| 在本机窗口中设置 | `python scripts/windows_deploy.py --setup-window` |
| 只验证已保存的连接，不创建节点 | `python scripts/windows_deploy.py --check` |

已有可信的单文件便携包时，可把命令里的 `scripts/windows_deploy.py` 换成 `FerryLite-Komari.pyz`。便携包仍需 Python 和 OpenSSH，复制它不会转移已保存的密钥。

## 直接在 VPS 上安装

使用[在线一键命令](deploy.md#在线一键部署)，填写非零月额度和重置日。代理安装成功后，遇到 Komari 域名提示时可直接回车跳过。要同步时，输入自己的监控站域名，再按提示输入管理员 API 密钥。**这种方式会让新 VPS 接触管理员密钥，只适用于可信机器。**

- 自动化环境可通过私有渠道临时提供以下两份凭据。两份齐备时安装器会自动同步。没有终端且未提供凭据时只配置本机限额。
- 文件应归 root 所有，权限为 `0400` 或 `0600`，每份只写一行。用完后撤回凭据，请勿放进镜像或探针配置。
- 选择 `--local-only` 可明确跳过监控。额度为 `0` 时也跳过。

| 文件 | 内容 |
| --- | --- |
| `/run/credentials/ferrylite/komari-host` | 自己的 HTTPS 监控站域名 |
| `/run/credentials/ferrylite/komari-api-key` | 管理员 API 密钥 |

若已在 VPS 上下载并检查完整仓库，也可在仓库根目录以 root 运行 `bash scripts/deploy-here.sh auto HK-VPS`，按提示提供域名和密钥。

## 已有 Linux 管理机

在装有 Python 3.10 或更新版本及 OpenSSH 客户端的受信任 Linux 电脑上，用 root 进入仓库根目录执行以下命令。

```bash
bash scripts/install-controller.sh
ferry-deploy --setup
```

首次设置输入域名和管理员 API 密钥。验证后，工具把私有配置存入管理机的 `/var/lib/ferrylite-controller/`。用 `ferry-deploy --check` 可验证连接。

新装时运行 `ferry-deploy VPS_IP`，把 `VPS_IP` 换成新机公网 IPv4。可用 `--port 2222 --prefix MyNode` 指定 SSH 端口和节点前缀，用 `--mode sum` 选择双向计费。本期已用量和时区可按提示填写，也可运行 `ferry-deploy VPS_IP --used 18.5GB --utc`。

## 补同步与故障恢复

如果已安装带限额的代理，但尚未接入监控、同步中断或卡片未确认，请在原部署端用 `--sync-only` 重试当前安装。补同步保留本地用量，不会重复补计。请勿同时传入 `--used` 或 `--utc`。

| 原部署方式 | 补同步命令 |
| --- | --- |
| Windows 电脑 | `python scripts/windows_deploy.py --sync-only` |
| VPS 在线一键安装 | `bash /root/ferrylite.sh --sync-only HK-VPS` |
| VPS 完整仓库 | `bash scripts/deploy-here.sh --sync-only HK-VPS` |
| Linux 管理机 | `ferry-deploy VPS_IP --sync-only` |

把 `HK-VPS` 换成实际节点前缀。如果已经尝试过注册，请在原电脑和原账户上使用同一 IP、SSH 端口和监控站，保留登记记录。安装器不会按名称或 IP 猜测旧节点。发现其他探针或无法确认创建结果时，请先在后台核对，避免重复注册。

## 核对额度与重置时间

在 Komari 查看节点是否上线，在 VPS 上执行 `sudo ferry-quota status` 查看本期用量、网卡、方向及下次重置时间。探针使用 `month_rotate` 设置重置日。选择 `UTC` 时，探针服务和本机限额都按 UTC 零点重置，否则按 VPS 本地零点重置。

VPS 约每 5 秒检查一次限额。达量时只暂停代理，SSH 和探针继续运行。探针和本机的采样时间不同，代理停用以 VPS 本地计量为准。直接修改后台阈值不会更改 VPS 上的限制。

## Horizon 流量卡片

工具只为公开 Horizon 站点的非隐藏节点设置卡片。首次同步会写入本期校准值（`trafficCalib`）、重置日（`trafficResetDays`）和时区偏移（`trafficResetTz`），并在 `custom_body` 中加入只作用于对应节点的显示代码。原设置备份在部署端该节点注册目录的 `horizon-backup.json`，请妥善保管。

- Horizon 1.10 标准卡片显示已用量、额度占比、剩余量、重置日和下次重置的 UTC 时间。已用量以同步时的 VPS 计量为起点，之后由主题根据探针数据估算。工具无法读取商家账单。
- 补同步保留已有的校准值。旧版计量记录缺少时区时，工具会跳过主题修改。
- 当月没有指定日期时，Horizon 按月末显示，VPS 限额顺延至下月 1 日。`local` 模式下，Horizon 记录同步时的 UTC 偏移，夏令时切换后可能有偏差。商家按 UTC 结算时建议选 `UTC`。
- 如需跳过主题写入，在部署端设置环境变量 `FERRY_HORIZON=0` 后启动工具。Windows 可先运行 `$env:FERRY_HORIZON = '0'`，再在同一 PowerShell 窗口运行部署命令。此时仍会同步节点额度和探针。VPS 入口的 `--local-only` 会跳过全部监控操作。

## 探针与 ICMP

安装器校验 [Komari Agent 1.6.20](https://github.com/komari-monitor/komari-agent/releases/tag/1.6.20) 的 SHA-256。探针使用独立服务 `ferrylite-monitor`，禁用远程终端、命令执行和自动更新。

安装器仅向 `ferrylite-monitor.service` 授予发送 ICMP 探测包所需的 `CAP_NET_RAW`。请在 Komari 后台确认已有分配给该节点的 ICMP 任务，安装器不会创建任务。权限生效后请查看新样本，历史丢包记录会保留，真实线路丢包也不会因此消失。
