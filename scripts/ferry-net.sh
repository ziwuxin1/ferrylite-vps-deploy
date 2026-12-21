#!/bin/bash
# FerryLite network tuning 1.0 | Debian 13 | VPS
# Original implementation. Design references: github.com/Kylin010/tcpfit,
# github.com/google/bbr, ESnet FasterData, Hysteria 2 performance guide.
# No network probes, external downloads, service restarts or live tc changes.
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C
umask 077

STATE=/var/lib/ferry-net
CONF=/etc/sysctl.d/95-ferry-net.conf
SNAP=$STATE/active
OSFILE=/etc/os-release
MEMFILE=/proc/meminfo
BOOTFILE=/proc/sys/kernel/random/boot_id
mode=tcp
mbps=0
custom_bw=0
rtt=0
fq=0
action=${1:-check}
tmp=
undo=0
attempted=0

say() { printf '%s\n' "$*"; }
warn() { printf '提示  %s\n' "$*" >&2; }
die() { printf '停止  %s\n' "$*" >&2; exit 1; }
exists() { [[ -e $1 || -L $1 ]]; }
usage() {
    local cmd=ferry-net
    [[ ${0##*/} == ferry-net ]] || cmd='bash ferry-net.sh'
    cat <<HELP
FerryLite  网络调优 1.0   Debian 13 VPS
  $cmd                       查看现状，不写入
  $cmd plan [选项]           预览建议
  sudo $cmd apply [选项]     仅本次启动试用，先备份
  sudo $cmd save             保存已试用的改动，重启后继续生效
  sudo $cmd rollback         撤销本工具的改动
  sudo $cmd check            显示现状和已记录的原值
选项仅用于 plan / apply
  --mode tcp|hy2|both     默认 tcp。hy2 只提高套接字缓冲区上限
  --mbps 500              目标单连接带宽，整数 1–10000 Mbps，与 --rtt 一起使用
  --rtt 160               实测往返毫秒数，整数 1–500。省略这对参数则保留 TCP 缓冲
  --fq                    可选，仅更改未来新队列的默认值，不替换运行中的队列
500 Mbps 和 160 ms 仅供演示。不会测速、切换内核、改防火墙、重启服务或机器。
HELP
}

if (( $# )); then shift; fi
case "$action" in
    -h|--help|help) usage; exit 0 ;;
    check|save|rollback) (( $# == 0 )) || die "该命令不接收额外参数" ;;
    plan|apply) ;;
    *) usage >&2; exit 2 ;;
esac
while (( $# )); do
    case "$1" in
        --mode) mode=${2:-}; [[ $mode == tcp || $mode == hy2 || $mode == both ]] || die "模式应为 tcp、hy2 或 both"; shift 2 ;;
        --mbps) custom_bw=1; mbps=${2:-}; [[ $mbps =~ ^[1-9][0-9]{0,4}$ ]] && (( mbps <= 10000 )) || die "带宽应为 1–10000 的整数"; shift 2 ;;
        --rtt) rtt=${2:-}; [[ $rtt =~ ^[1-9][0-9]{0,2}$ ]] && (( rtt <= 500 )) || die "往返延迟应为 1–500 的整数"; shift 2 ;;
        --fq) fq=1; shift ;;
        *) die "未知参数 $1，请用 --help 查看用法" ;;
    esac
done
if [[ $mode == hy2 ]] && (( rtt || fq || custom_bw )); then
    die "hy2 模式不使用 TCP 参数，请省略 --rtt、--mbps 和 --fq"
fi
if (( (custom_bw && !rtt) || (!custom_bw && rtt) )); then
    die "请同时指定 --mbps 和 --rtt，或两者都省略。"
fi
[[ -r $OSFILE && -r $MEMFILE && -r $BOOTFILE ]] || die "请在 Debian 13 VPS 上运行"
grep -Eq '^ID="?debian"?$' "$OSFILE" && grep -Eq '^VERSION_ID="?13"?$' "$OSFILE" ||
    [[ $action == rollback ]] || die "该版本仅针对 Debian 13"
command -v sysctl >/dev/null || die "缺少 sysctl，请检查 procps 软件包"
boot=$(<"$BOOTFILE")
[[ $boot =~ ^[a-f0-9-]{36}$ ]] || die "无法确认本次启动标识"
ram=$(awk '/^MemTotal:/ {print int($2/1024); exit}' "$MEMFILE")
[[ $ram =~ ^[1-9][0-9]*$ ]] || die "无法读取内存大小"
cc=net.ipv4.tcp_congestion_control
qd=net.core.default_qdisc
avail=net.ipv4.tcp_available_congestion_control
keys=("$cc" "$qd" net.ipv4.tcp_rmem net.ipv4.tcp_wmem net.core.rmem_max net.core.wmem_max)
declare -a edits=()
value() {
    local raw
    raw=$(sysctl -n "$1") || return 1
    [[ -n $raw ]] || return 1
    awk '{$1=$1; print}' <<<"$raw"
}
valid() {
    case "$1" in
        net.ipv4.tcp_congestion_control|net.core.default_qdisc) [[ $2 =~ ^[a-zA-Z0-9_-]+$ ]] ;;
        net.ipv4.tcp_[rw]mem) [[ $2 =~ ^[0-9]+\ [0-9]+\ [0-9]+$ ]] ;;
        net.core.[rw]mem_max) [[ $2 =~ ^[0-9]+$ ]] ;;
        *) return 1 ;;
    esac
}
add() {
    local key=$1 old=$2 new=$3
    valid "$key" "$old" && valid "$key" "$new" || die "读取到不支持的参数值 $key"
    [[ $old != "$new" ]] || return 0
    edits+=("$key|$old|$new")
    printf '  %s   %s  →  %s\n' "$key" "$old" "$new"
}
plan() {
    local old key low base high bdp target maxmb=8
    say "方案  $mode    内存 $ram MiB    改动对本机整个网络命名空间生效"
    if [[ $mode != hy2 ]]; then
        old=$(value "$cc")
        add "$cc" "$old" bbr
        if (( fq )); then
            old=$(value "$qd")
            add "$qd" "$old" fq
            warn "只设置默认队列，不修改现有网卡的 qdisc。"
        fi
        if (( rtt > 0 )); then
            # Mbps * ms * 125 = bytes. Round 2 x BDP up to a multiple of 4 MiB.
            bdp=$((mbps * rtt * 125))
            target=$(( (2 * bdp + 4194303) / 4194304 * 4 ))
            if (( ram >= 6144 )); then maxmb=128
            elif (( ram >= 3072 )); then maxmb=64
            elif (( ram >= 2048 )); then maxmb=32
            elif (( ram >= 1024 )); then maxmb=16
            fi
            if (( target > maxmb )); then
                warn "估算值 $target MiB 超过脚本的内存保护上限，按 $maxmb MiB 处理。"
                target=$maxmb
            fi
            say "  $mbps Mbps × $rtt ms    BDP $bdp 字节    TCP 自动缓冲上限目标 $target MiB"
            for key in net.ipv4.tcp_rmem net.ipv4.tcp_wmem; do
                old=$(value "$key")
                valid "$key" "$old" || die "缓冲区格式异常 $key"
                read -r low base high <<<"$old"
                if (( high < target * 1048576 )); then
                    add "$key" "$old" "$low $base $((target * 1048576))"
                fi
            done
            if [[ $(value net.ipv4.tcp_moderate_rcvbuf) != 1 || $(value net.ipv4.tcp_window_scaling) != 1 ]]; then
                warn "TCP 接收自动调节或窗口缩放已关闭，请检查现有策略，增大上限可能无效。"
            fi
        else
            say "  未指定 RTT，保持 TCP 收发缓冲区不变。"
        fi
    fi
    if [[ $mode != tcp ]]; then
        say "  Hy2 模式提高通用套接字上限到至少 16 MiB，影响所有协议。"
        for key in net.core.rmem_max net.core.wmem_max; do
            old=$(value "$key")
            valid "$key" "$old" || die "参数格式异常 $key"
            if (( old < 16777216 )); then add "$key" "$old" 16777216; fi
        done
    fi
    if (( ${#edits[@]} == 0 )); then say "没有需要改动的参数。"; fi
}

# Snapshot is plain data, never interpreted as shell commands.
load_snapshot() {
    local line key old new
    [[ -f $SNAP && ! -L $SNAP ]] || die "没有有效的试用记录。请先运行 apply。"
    mapfile -t lines <"$SNAP"
    (( ${#lines[@]} >= 2 && ${#lines[@]} <= 7 )) || die "快照长度异常"
    saved_boot=${lines[0]}
    [[ $saved_boot =~ ^[a-f0-9-]{36}$ ]] || die "快照头异常"
    edits=("${lines[@]:1}")
    for line in "${edits[@]}"; do
        IFS='|' read -r key old new <<<"$line"
        valid "$key" "$old" && valid "$key" "$new" || die "快照格式异常，拒绝写入"
    done
}
render() {
    local line key old new
    printf '# ferry-net v1  %s\n' "$saved_boot"
    for line in "${edits[@]}"; do
        IFS='|' read -r key old new <<<"$line"
        printf '%s = %s\n' "$key" "$new"
    done
}
check_conf() {
    [[ -f $CONF && ! -L $CONF ]] && render | cmp -s "$CONF" - ||
        die "$CONF 不是本次生成的文件，或已被编辑，已保留原件。"
}
status() {
    local k line key old new cur
    say "内核 $(uname -r)    内存 $ram MiB"
    for k in "$avail" "${keys[@]}" net.ipv4.tcp_moderate_rcvbuf net.ipv4.tcp_window_scaling; do
        printf '  %-42s %s\n' "$k" "$(value "$k" || printf '未知')"
    done
    if command -v tc >/dev/null; then
        say "当前队列（可能与默认值不同）"
        tc qdisc show || warn "无法读取网卡队列"
    fi
    if (( EUID != 0 )); then
        say "以 root 运行 check 可查看原值与保存状态。"
    elif exists "$SNAP"; then
        load_snapshot
        if exists "$CONF"; then check_conf; say "状态  已保存到 $CONF"
        elif [[ $saved_boot != "$boot" ]]; then say "状态  上次试用已随重启结束。运行 rollback 可清理快照。"
        else say "状态  试用中，重启后失效。"
        fi
        for line in "${edits[@]}"; do
            IFS='|' read -r key old new <<<"$line"
            cur=$(value "$key" || printf '未知')
            printf '  %s   原值 %s   目标 %s   现值 %s\n' "$key" "$old" "$new" "$cur"
            if [[ $cur != "$new" ]]; then warn "$key 与目标不一致，请检查其他配置或模块。"; fi
        done
    elif exists "$CONF"; then warn "存在同名文件但没有快照，脚本不会覆盖它。"
    else say "状态  暂无试用记录。"; fi
}
write_value() {
    local key=$1 val=$2 actual
    sysctl -q -w "$key=$val" || return 1
    actual=$(value "$key") || return 1
    [[ $actual == "$val" ]]
}
restore() {
    local line key old new cur failed=0 count=$1
    for line in "${edits[@]:0:count}"; do
        IFS='|' read -r key old new <<<"$line"
        if ! cur=$(value "$key"); then warn "无法读取 $key"; failed=1; continue; fi
        if [[ $cur == "$old" ]]; then continue; fi
        if [[ $cur != "$new" ]]; then
            warn "$key 已由其他程序修改，保留当前值 $cur。"
            continue
        fi
        if write_value "$key" "$old"; then say "已恢复 $key"
        else warn "未能恢复 $key"; failed=1; fi
    done
    if (( failed )); then warn "快照已保留，请检查错误后重试 rollback。"; return 1; fi
    return 0
}
undo_trial() {
    # Do the rollback in the normal shell on a failed write. EXIT is a
    # fallback for interruptions, where shell versions handle $? differently.
    undo=0
    trap '' HUP INT TERM
    warn "试用中断，尝试恢复改动。"
    if restore "$attempted"; then
        mv -T -- "$SNAP" "$STATE/last" || warn "快照未归档，请检查 $SNAP。"
    else
        warn "恢复不完整，请查看 $SNAP。"
    fi
}
cleanup() {
    local rc=$?
    trap - EXIT
    if (( undo )); then undo_trial; rc=1; fi
    if [[ -n $tmp ]]; then rm -f -- "$tmp" || true; fi
    exit "$rc"
}
apply() {
    local line key old new list cur
    if exists "$SNAP"; then die "已有快照，请先用 check 查看，再选择 save 或 rollback。"; fi
    if exists "$CONF"; then die "同名配置已存在，不覆盖 $CONF"; fi
    plan
    (( ${#edits[@]} > 0 )) || return 0
    for line in "${edits[@]}"; do
        IFS='|' read -r key old new <<<"$line"
        if [[ $key == "$cc" ]]; then
            list=$(value "$avail")
            if [[ " $list " != *" bbr "* ]]; then
                modprobe tcp_bbr || die "无法加载 tcp_bbr，请检查内核或虚拟化权限"
                list=$(value "$avail")
                [[ " $list " == *" bbr "* ]] || die "当前内核没有可用的 BBR"
            fi
        elif [[ $key == "$qd" ]]; then
            modprobe sch_fq || die "无法加载 sch_fq，请省略 --fq"
        fi
    done
    tmp=$(mktemp "$STATE/.trial.XXXXXX")
    printf '%s\n' "$boot" "${edits[@]}" >"$tmp"
    mv -T -- "$tmp" "$SNAP"
    tmp=
    undo=1
    for line in "${edits[@]}"; do
        IFS='|' read -r key old new <<<"$line"
        if ! cur=$(value "$key") || [[ $cur != "$old" ]]; then
            undo_trial
            die "$key 在试用前发生变化或无法读取"
        fi
        attempted=$((attempted + 1))
        if ! write_value "$key" "$new"; then
            undo_trial
            die "写入或回读失败 $key"
        fi
    done
    undo=0
    say "试用成功。用新连接测试，满意后运行 save，撤销用 rollback。"
    if [[ $mode != hy2 ]]; then
        say "已有监听进程可能沿用原算法。可用 ss -tin 核对，必要时在维护窗口手动重启节点服务。"
    fi
}
save() {
    local line key old new cur
    load_snapshot
    if exists "$CONF"; then check_conf; say "已保存，无需重复操作。"; return 0; fi
    [[ $saved_boot == "$boot" ]] || die "试用期间已重启，请先 rollback 清理旧记录，再重新试用。"
    for line in "${edits[@]}"; do
        IFS='|' read -r key old new <<<"$line"
        cur=$(value "$key")
        [[ $cur == "$new" ]] || die "$key 已变化，拒绝保存"
    done
    [[ -d /etc/sysctl.d ]] || die "缺少 /etc/sysctl.d"
    tmp=$(mktemp /etc/sysctl.d/.ferry-net.XXXXXX)
    render >"$tmp"
    chmod 0644 "$tmp"
    ln -T -- "$tmp" "$CONF" || die "无法安全创建 $CONF"
    say "已保存到 $CONF。请在下次启动后用 check 验证，其他配置也可能设置相同参数。"
}
rollback() {
    if ! exists "$SNAP" && ! exists "$CONF"; then say "没有需要撤销的记录。"; return 0; fi
    load_snapshot
    if exists "$CONF"; then
        check_conf
    elif [[ $saved_boot != "$boot" ]]; then
        mv -T -- "$SNAP" "$STATE/last"
        say "未保存的试用已随重启结束。仅归档旧快照，未改当前内核。"
        return 0
    fi
    restore "${#edits[@]}"
    if exists "$CONF"; then
        check_conf
        rm -- "$CONF"
    fi
    mv -T -- "$SNAP" "$STATE/last"
    say "回滚处理结束。原始记录保存在 $STATE/last。"
}

case "$action" in
    check) status; exit 0 ;;
    plan) plan; exit 0 ;;
esac
(( EUID == 0 )) || die "写操作需要 root，请使用 sudo 或在 root 会话下运行。"
if [[ $action != rollback ]] && command -v systemd-detect-virt >/dev/null && systemd-detect-virt --container --quiet; then
    die "检测到容器，请在独立 Debian 13 虚拟机上运行。"
fi
[[ ! -L $STATE ]] || die "状态目录不能是符号链接"
mkdir -p -- "$STATE"
[[ $(stat -c '%u:%a' "$STATE") == 0:700 ]] || die "请检查状态目录，应为 root 所有且权限 0700"
exec 9<"$STATE"
flock -n 9 || die "另一个实例正在操作，请稍后重试"
trap cleanup EXIT
trap 'if (( undo )); then undo_trial; fi; exit 130' HUP INT TERM
case "$action" in
    apply) apply ;;
    save) save ;;
    rollback) rollback ;;
esac
