# 新 VPS 自动接入 Komari

在一台受信任的 Linux 管理机上配置一次。以后从这台机器运行 `ferry-deploy 新机公网IPv4`，填写月额度和重置日，用 SSH 登录新机。管理机会安装代理、创建独立的 Komari 节点、写入和回读额度，并向新机交付该节点自己的探针配置。

此入口专用于 **[monitor.ferrylite.cc](https://monitor.ferrylite.cc/) 的管理员**，按 Komari **1.6.2** 接口实现。它会在该站创建节点并上报新 VPS 的机器信息。使用其他监控站或只需本机限额时，请用[普通安装](deploy.md)，该方式不会注册到此站。

## 一次性设置

管理机需要 Linux、Python 3.10 或更新版本、OpenSSH 客户端和能访问监控站的 HTTPS 连接。可用运行 Komari 后台的主机，也可用单独的可信管理机。请先核实管理机的访问权限，Komari 1.6.2 的 API 密钥拥有后台管理权限。

在监控站后台打开[账号与安全 → 登录认证](https://monitor.ferrylite.cc/admin/settings/sign-on)，找到页面底部的 **API 密钥**。有值时沿用已有密钥，以免影响其他接入。空白时点击「生成」，复制密钥并点击「保存」。通用设置中的自动发现密钥只能注册探针，无法更新流量限额。

在管理机上以 root 进入经过检查的本仓库根目录并执行以下命令。若管理工具已经安装，只需执行第二行。

```bash
bash scripts/install-controller.sh
ferry-deploy --setup
```

在不回显的提示中输入 Komari 后台生成的管理员 API 密钥。验证成功后密钥保存在管理机的 `/var/lib/ferrylite-controller/api-key.json`，权限为 `0600`。不要把密钥放入安装命令、聊天、客户端配置或 GitHub。单个 Agent Token 无法修改额度。

- `ferry-deploy --check` 只验证身份，不创建节点。更换管理员密钥时再运行一次 `--setup`。
- 管理工具按需运行，不开监听端口。管理机不保存新机的 SSH 密码，不向新机转发 SSH Agent。
- 管理机的 `/var/lib/ferrylite-controller/` 包含密钥和每次部署的注册记录，请仅作私密备份。丢失记录后不要盲目重试注册。

## 每次新装

将下列示例中的 `VPS_IP` 换成新 VPS 的公网 IPv4。管理机须能以 root 连接该 VPS。首次连接请与商家控制台核对 SSH 主机指纹。用密码或管理机已配置的默认密钥登录。

```bash
ferry-deploy VPS_IP
```

例如月额度填 `1.5TB`，重置日填 `15`，表示每月 15 日按新 VPS 的本地时间零点重新计量出站流量。商家按双向计费时加 `--mode sum`。如需指定 SSH 端口和节点名称前缀，可用 `ferry-deploy VPS_IP --port 2222 --prefix HK-VPS`。

程序会先验证后台身份，再执行新机安装。请从**新 VPS** 安全下载 `/root/student-proxy.yaml`。合并到 Nikki 时请同时复制相应的月流量提供商，详见[合并方式](deploy.md#保留原来的机场和其他-vps)。

## 如何核对

1. 新 VPS 上执行 `sudo ferry-quota status`，查看本期用量、计费网卡、方向和下次重置时间。本机每约 5 秒检查一次，达到限额后暂停代理，继续监控。
2. 管理机会把字节额度和计费方向写入 Komari 并回读。1.6.2 的月重置由探针按 `month_rotate` 执行。探针和本地计量程序使用相同的网卡、时区及重置日。若某月缺少指定日期，顺延到下月 1 日。
3. 在后台确认新节点已上线。管理机还会检查后台是否收到了该节点的版本信息。因启动时间、采样间隔、重启和保存周期不同，面板和本机数字可能有差异。停用以本机为准，商家账单以商家为准。

## 仅重试同步

如果已安装带限额的版本，监控注册或探针安装未完成，在**同一台管理机**上对原 IP 和 SSH 端口运行以下命令。

```bash
ferry-deploy VPS_IP --sync-only
```

此操作只适用于本工具管理的带限额新机。它保留本地流量账本，不重装代理，不按名称或 IP 猜测后台旧节点。后台节点通过安装编号、登记的 UUID 和 Token 核对。发现其他 Komari 探针会停止。创建请求结果不明时会保留待核实的登记记录并停止自动重试，先在后台按该记录中的新名称核对，避免重复注册。

监控采用 [Komari Agent 1.6.20](https://github.com/komari-monitor/komari-agent/releases/tag/1.6.20)，安装时核对 SHA-256。独立服务名是 `ferrylite-monitor`，关闭远程终端、命令执行和自动更新。探针不可用时本地限额继续执行。当前流程只在部署或明确重试时同步额度，直接在后台修改阈值不会改动 VPS 的本地限制。
