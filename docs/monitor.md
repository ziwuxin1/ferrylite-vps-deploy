# 新 VPS 自动接入 Komari

**推荐直接用个人 Windows 电脑部署。** 管理员 API 密钥只需在电脑上配置一次。以后每台新 VPS 安装成功后，工具自动读取这台机器上的限额，注册独立的 Komari 节点，写入额度和计费方向，再从后台回读核对。无需固定管理服务器、修改 Komari Docker 容器或让电脑持续开机。

此入口专用于 **[monitor.ferrylite.cc](https://monitor.ferrylite.cc/) 的管理员**，按 Komari **1.6.2** 接口实现。它会在该站创建节点并上报新 VPS 的机器信息。使用其他监控站或只需本机限额时，请用[普通安装](deploy.md)，该方式不会注册到此站。

## 准备 Komari API 密钥

在监控站后台打开[账号与安全 → 登录认证](https://monitor.ferrylite.cc/admin/settings/sign-on)，找到页面底部的 **API 密钥**。有值时沿用已有密钥，以免影响其他接入。空白时点击「生成」，复制密钥并点击「保存」。通用设置中的自动发现密钥只能注册探针，无法更新流量限额。

管理员 API 密钥具有后台管理权限。只在工具的不回显提示中输入，切勿写进命令、Git 仓库、安装包、聊天或客户端 YAML。公开仓库不包含任何管理员密钥。

## Windows 电脑部署

在受信任的 Windows 电脑上准备 Python 3.11 或更高版本和 OpenSSH 客户端。工具只使用 Python 标准库，无需安装第三方包。确认电脑可通过 HTTPS 访问监控站，并可通过 SSH 以 root 登录目标 VPS。

### 第一次和以后每次新装

在获取并检查过的完整仓库根目录打开 PowerShell，执行以下命令。

```powershell
python scripts/windows_deploy.py
```

1. 首次运行时，在不回显的提示中粘贴管理员 API 密钥。通过 Komari 身份验证后，工具使用 Windows DPAPI 按当前用户加密保存到 `%LOCALAPPDATA%\FerryLite\Komari\komari.dpapi`。在这台电脑上以同一 Windows 用户再次运行即可复用。更换电脑或 Windows 用户后需要重新设置。
2. 选择 `1` 部署新机，填写公网 IPv4、SSH 端口（默认 `22`）和节点名前缀（默认 `VPS`）。填写非零月额度（例如 `1.5TB`）和重置日（例如 `15`）。重置时间按新机本地时区计算。默认 `up` 只计出站，双向计费请在启动时运行 `python scripts/windows_deploy.py --mode sum`。
3. 首次连接时对照 VPS 商家控制台核实 SSH 主机指纹，再以 root 登录。代理安装成功后，工具从新机读取安装编号和实际生效的限额，再同步到 Komari 并安装探针。新机只接收自己的探针凭据，管理员密钥留在 Windows 电脑上。
4. 从**新 VPS** 安全下载 `/root/student-proxy.yaml`。合并到 Nikki 时请同时复制相应的月流量提供商，详见[合并方式](deploy.md#保留原来的机场和其他-vps)。

### 单文件便携版

如果已有可信的 `FerryLite-Komari.pyz`，在文件所在目录运行 `python FerryLite-Komari.pyz`。参数与脚本相同，例如 `python FerryLite-Komari.pyz --check`。便携包仍需要 Python 和 OpenSSH，复制安装包不会转移已保存的密钥。也可在完整仓库根目录自行打包。

```powershell
python scripts/build-portable.py FerryLite-Komari.pyz
```

### 检查和补同步

| 目的 | 在仓库根目录执行 |
| --- | --- |
| 首次单独设置或更换密钥 | `python scripts/windows_deploy.py --setup` |
| 在本机窗口中验证并保存密钥 | `python scripts/windows_deploy.py --setup-window` |
| 只检查已保存密钥的 API 身份，不创建节点 | `python scripts/windows_deploy.py --check` |
| 给已启用限额的 FerryLite VPS 补同步，或重试中断的监控接入 | `python scripts/windows_deploy.py --sync-only` |

也可从菜单选择 `2` 只同步。若之前已经尝试注册，请使用原电脑、原 Windows 用户和相同的新机 IP、SSH 端口重试。保留本地登记记录，避免重复注册。

## 直接在新 VPS 上执行（可选）

只在**全新且可信**的 VPS 上使用此方式。每台新机都要接触有后台管理权限的 API 密钥，暴露范围比从个人电脑部署更大。以 root 进入经过检查的完整仓库根目录，按需要选择一个命令。

```bash
bash scripts/deploy-here.sh auto HK-VPS
```

如果已经用 FerryLite 安装并启用了本地限额，且尚未安装监控探针，只补同步可执行以下命令。前缀 `HK-VPS` 可省略。

```bash
bash scripts/deploy-here.sh --sync-only HK-VPS
```

按提示在每台新机上单次输入管理员 API 密钥，输入时不回显。自动化环境也可以通过私有凭据渠道临时提供 `/run/credentials/ferrylite/komari-api-key`，文件归 root 所有，权限为 `0400` 或 `0600`。用完后撤回临时凭据，不要把管理员密钥保存在 VPS 镜像或探针配置里。

## 已有 Linux 管理机（可选）

管理机需要 Linux、Python 3.10 或更新版本、OpenSSH 客户端和能访问监控站的 HTTPS 连接。可用运行 Komari 后台的主机，也可用单独的可信管理机。

### 一次性设置

在管理机上以 root 进入经过检查的本仓库根目录并执行以下命令。若管理工具已经安装，只需执行第二行。

```bash
bash scripts/install-controller.sh
ferry-deploy --setup
```

在不回显的提示中输入 Komari 后台生成的管理员 API 密钥。验证成功后密钥保存在管理机的 `/var/lib/ferrylite-controller/api-key.json`，权限为 `0600`。不要把密钥放入安装命令、聊天、客户端配置或 GitHub。单个 Agent Token 无法修改额度。

- `ferry-deploy --check` 只验证身份，不创建节点。更换管理员密钥时再运行一次 `--setup`。
- 管理工具按需运行，不开监听端口。管理机不保存新机的 SSH 密码，不向新机转发 SSH Agent。
- 管理机的 `/var/lib/ferrylite-controller/` 包含密钥和每次部署的注册记录，请仅作私密备份。丢失记录后不要盲目重试注册。

### 每次新装

将下列示例中的 `VPS_IP` 换成新 VPS 的公网 IPv4。管理机须能以 root 连接该 VPS。首次连接请与商家控制台核对 SSH 主机指纹。用密码或管理机已配置的默认密钥登录。

```bash
ferry-deploy VPS_IP
```

例如月额度填 `1.5TB`，重置日填 `15`，表示每月 15 日按新 VPS 的本地时间零点重新计量出站流量。商家按双向计费时加 `--mode sum`。如需指定 SSH 端口和节点名称前缀，可用 `ferry-deploy VPS_IP --port 2222 --prefix HK-VPS`。

### 仅重试同步

如果已安装带限额的版本，监控注册或探针安装未完成，在**同一台管理机**上对原 IP 和 SSH 端口运行以下命令。

```bash
ferry-deploy VPS_IP --sync-only
```

## 如何核对

1. 新 VPS 上执行 `sudo ferry-quota status`，查看本期用量、计费网卡、方向和下次重置时间。本机大约每 5 秒检查一次，达到限额后暂停代理，继续监控。
2. 工具会把字节额度和计费方向写入 Komari 并回读。1.6.2 的月重置由探针按 `month_rotate` 执行。探针和本地计量程序使用相同的网卡、时区及重置日。若某月缺少指定日期，顺延到下月 1 日。
3. 在后台确认新节点已上线。因启动时间、采样间隔、重启和保存周期不同，面板和本机数字可能有差异。停用以本机为准，商家账单以商家为准。

## 同步中断怎么办？

`--sync-only` 只适用于本工具管理的带限额新机。它保留本地流量账本，不重装代理，不按名称或 IP 猜测后台旧节点。后台节点通过安装编号、登记的 UUID 和 Token 核对。发现其他 Komari 探针会停止。创建请求结果不明时会保留待核实的登记记录并停止自动重试，先在后台按该记录中的新名称核对，避免重复注册。

监控采用 [Komari Agent 1.6.20](https://github.com/komari-monitor/komari-agent/releases/tag/1.6.20)，安装时核对 SHA-256。独立服务名是 `ferrylite-monitor`，关闭远程终端、命令执行和自动更新。探针不可用时本地限额继续执行。当前流程只在部署或明确重试时同步额度，直接在后台修改阈值不会改动 VPS 的本地限制。
