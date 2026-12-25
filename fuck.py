#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fuck.py — 跨平台（Windows / macOS）Adobe 后台验证与遥测屏蔽工具。

功能：
  1. 在线同步社区长期维护的 Adobe 屏蔽规则源（超时自动降级到内置列表）；
  2. 自动解析规则、过滤注释/空行/误伤官网的域名，去重排序后写入系统 hosts；
  3. 可选清理本机正版验证后台服务 (AGS / AGM)；
  4. 检测本地代理，若发现 Clash/Mihomo/Surge 等正在运行，生成可直接导入的
     Clash / Mihomo 规则片段 adobe_block_rules.yaml（解决代理接管 DNS 的问题）。

用法：
  python fuck.py                 拉取最新规则 + 写入 hosts + 刷新 DNS
  python fuck.py --offline       仅用内置规则（不联网）
  python fuck.py --restore       一键清理本脚本写入的规则并刷新 DNS
  python fuck.py --clean-ags     额外停止并移除 Adobe 正版验证后台服务
  python fuck.py --no-ags-prompt 屏蔽时不询问是否清理 AGS（默认会询问）
  python fuck.py --help

零第三方依赖，仅使用 Python 3 标准库。
"""

import argparse
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

# --------------------------------------------------------------------------- #
# 常量定义
# --------------------------------------------------------------------------- #

# hosts 中本脚本写入区块的起止标记。
START_TAG = "# >>> fuck.py: Adobe 屏蔽区块开始 (block adobe verification) >>>"
END_TAG = "# <<< fuck.py: Adobe 屏蔽区块结束 (block adobe verification) <<<"

# 兼容 v1 旧脚本写入的区块标记：写入和 --restore 时一并清理，避免新旧规则并存。
LEGACY_START_TAGS = ["# Block Adobe Verification"]
LEGACY_END_TAGS = ["# End Block Adobe Verification"]

# 屏蔽时使用的目标地址（0.0.0.0 黑洞路由，比 127.0.0.1 更快并避免本机端口探测）。
SINK_IP = "0.0.0.0"

# 社区长期维护的规则源（按顺序尝试，任一成功且解析出足够域名即停止）。
# 全部为纯文本 hosts 格式，每行形如 "0.0.0.0 <domain>"。
RULE_SOURCES = [
    "https://raw.githubusercontent.com/ignaciocastro/a-dove-is-dumb/main/list.txt",
    "https://a.dove.isdumb.one/list.txt",  # 官方短链，直连 CDN
    "https://cdn.jsdelivr.net/gh/ignaciocastro/a-dove-is-dumb@main/list.txt",  # jsDelivr 镜像
    "https://raw.githubusercontent.com/Ruddernation-Designs/Adobe-URL-Block-List/master/hosts",
]

# 在线规则拉取失败时使用的内置保底列表（保持小巧、经过验证）。
BUILTIN_DOMAINS = [
    "adobe.io",
    "ic.adobe.io",
    "cc-api-data.adobe.io",
    "gcos.adobe.io",
    "hbc.adobe.io",
    "lcs-robs.adobe.io",
    "lcs-ulecs.adobe.io",
    "crs.cr.adobe.com",
    "fp.adobestats.io",
    "prod.adobegenuine.com",
    "adobestats.io",
    "adobegenuine.com",
    "adobedtm.com",
]

# 白名单：这些官网域名绝不允许被屏蔽（及其子域名）。
WHITELIST = {
    "www.adobe.com",
    "adobe.com",
    "helpx.adobe.com",
}

# 提取域名用的正则（只接受合法的普通域名，带点号，不接受 IP）。
_DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")

# 行首可能出现的 IP 地址（IPv4 / IPv6）。
_IP_RE = re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$|^[0-9a-fA-F:]+:[0-9a-fA-F:]*$")

# 网络请求超时（秒）。
FETCH_TIMEOUT = 5

# 兜底提示：代理检测的常见本地端口与进程关键字。
PROXY_PORTS = [7890, 7897, 7891, 7892, 1080, 1081, 10808, 10809, 6152, 6153, 1087]
PROXY_PROC_KEYWORDS = [
    "clash", "mihomo", "clash-verge", "clash verge", "cfw",
    "surge", "v2rayn", "v2ray", "xray", "shadowsocks", "ss-local",
    "qv2ray", "nekoray", "hiddify", "sing-box", "flclash",
]

# 代理接管 DNS 时，随机子域名可能绕过 hosts，故 Clash 规则中给出正则拦截。
# 实测规则源中大量形如 0mo5a70cqa.adobe.io / 0bj2epfqn1.adobestats.io 的 10 位随机子域名。
CLASH_YAML_NAME = "adobe_block_rules.yaml"


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #

def log(msg, symbol="•"):
    """统一格式的终端日志输出。"""
    print(f"[{symbol}] {msg}")


def get_hosts_path():
    """返回当前系统的 hosts 文件路径。"""
    system = platform.system()
    if system == "Windows":
        return (
            Path(os.environ.get("SystemRoot", r"C:\Windows"))
            / "System32" / "drivers" / "etc" / "hosts"
        )
    elif system == "Darwin":
        return Path("/etc/hosts")
    else:
        raise OSError("不支持的操作系统: %s（本脚本仅支持 Windows 与 macOS）" % system)


def is_admin():
    """判断当前进程是否拥有管理员 / root 权限。"""
    if platform.system() == "Windows":
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    return os.geteuid() == 0


def permission_tip():
    """权限不足时的系统对应提权提示。"""
    if platform.system() == "Windows":
        return "请右键【以管理员身份运行】终端（CMD / PowerShell），再执行 python fuck.py"
    return "请使用 sudo 运行：sudo python3 fuck.py"


# --------------------------------------------------------------------------- #
# 规则源拉取与解析
# --------------------------------------------------------------------------- #

def fetch_text(url, timeout=FETCH_TIMEOUT):
    """用标准库 urllib 拉取纯文本规则，带 UA（部分 CDN 会拒绝无 UA 的请求）。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; fk_adobe/2.0)",
        "Accept": "text/plain,*/*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace")


def _is_ip(token):
    return bool(_IP_RE.match(token))


def _normalize_domain(token):
    """把一行中的候选 token 规范化成小写域名；不合法返回 None。"""
    if not token:
        return None
    # 去掉行内注释与首尾空白
    token = token.split("#", 1)[0].strip().strip(".").lower()
    if not token or _is_ip(token):
        return None
    if not _DOMAIN_RE.match(token):
        return None
    return token


def parse_hosts_lines(text):
    """解析 hosts 格式文本，返回候选域名集合（未做白名单过滤）。"""
    domains = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        # 去掉行内注释，按空白切分
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        tokens = line.split()
        # hosts 行格式：<ip> <domain> [<domain2> ...]
        # 若首段不是 IP，则认为整行都是域名（如部分 pihole 列表）。
        candidates = tokens[1:] if (_is_ip(tokens[0]) and len(tokens) > 1) else tokens
        for tok in candidates:
            dom = _normalize_domain(tok)
            if dom:
                domains.add(dom)
    return domains


def is_whitelisted(domain):
    """判断域名是否命中白名单（精确匹配官网域名，避免误伤官网）。

    注意：只精确匹配 www.adobe.com / adobe.com / helpx.adobe.com，
    不能按 "*.adobe.com" 后缀匹配——否则 activate.adobe.com、
    licenses.adobe.com 等需要屏蔽的激活服务器会被一起放过。
    """
    return domain in WHITELIST


def fetch_remote_domains():
    """依次尝试社区规则源，返回 (域名集合, 命中的源 URL)。

    全部失败时返回 (None, None)，由调用方降级到内置列表。
    """
    for url in RULE_SOURCES:
        try:
            log("正在拉取规则源: %s" % url)
            text = fetch_text(url)
            domains = parse_hosts_lines(text)
            if len(domains) >= 10:  # 至少解析出一些规则，认为有效
                log("拉取成功：%s 条规则（去重前）" % len(domains), "✓")
                return domains, url
            log("返回内容过少（%d 条），换下一个源" % len(domains), "!")
        except Exception as exc:  # 网络/超时/HTTP 错误一律降级
            log("拉取失败：%s（%s）" % (url, type(exc).__name__), "!")
    return None, None


def build_domain_set(offline=False):
    """汇总最终要写入的域名集合（已去重、过滤白名单、排序）。

    返回 (sorted_domains, stats)。
    """
    stats = {"remote_total": 0, "whitelist_removed": 0, "source": "内置"}

    if offline:
        collected = set(BUILTIN_DOMAINS)
    else:
        remote, source = fetch_remote_domains()
        if remote:
            stats["source"] = source
            # 内置域名始终并集，保证关键域名不丢失
            collected = remote | set(BUILTIN_DOMAINS)
        else:
            log("所有在线规则源均不可用，自动降级到内置保底列表", "!")
            collected = set(BUILTIN_DOMAINS)

    stats["remote_total"] = len(collected)

    # 白名单过滤（确保官网绝不被屏蔽）
    whitelisted = {d for d in collected if is_whitelisted(d)}
    filtered = collected - whitelisted

    stats["whitelist_removed"] = len(whitelisted)
    stats["final_total"] = len(filtered)

    return sorted(filtered), stats


# --------------------------------------------------------------------------- #
# hosts 读写
# --------------------------------------------------------------------------- #

def remove_existing_block(content):
    """删除 hosts 中本脚本写入的区块（含 v1 旧标记），返回清理后的文本。"""
    start_tags = {START_TAG, *LEGACY_START_TAGS}
    end_tags = {END_TAG, *LEGACY_END_TAGS}
    lines = content.splitlines()
    cleaned = []
    in_block = False
    for line in lines:
        stripped = line.strip()
        if stripped in start_tags:
            in_block = True
            continue
        if stripped in end_tags:
            in_block = False
            continue
        if not in_block:
            cleaned.append(line)
    # 清理末尾多余空行
    while cleaned and not cleaned[-1].strip():
        cleaned.pop()
    return "\n".join(cleaned)


def compose_blocks(domains):
    """把域名列表拼成 hosts 区块文本。"""
    rules = ["%s %s" % (SINK_IP, d) for d in domains]
    return "\n".join([START_TAG, *rules, END_TAG]) + "\n"


def write_hosts(domains):
    """把域名区块写入系统 hosts（原子替换，避免半截写入）。"""
    hosts_path = get_hosts_path()
    try:
        raw = hosts_path.read_text(encoding="utf-8", errors="replace")
        cleaned = remove_existing_block(raw)

        if domains:
            final_content = (cleaned + "\n\n" if cleaned.strip() else "") + compose_blocks(domains)
        else:
            final_content = cleaned + ("\n" if cleaned else "")
        final_content = final_content.rstrip("\n") + "\n"

        # 原子写入：先写临时文件再替换，并保留原权限
        tmp_path = hosts_path.with_name(hosts_path.name + ".fuckpy.tmp")
        tmp_path.write_text(final_content, encoding="utf-8")
        try:
            os.chmod(tmp_path, hosts_path.stat().st_mode & 0o7777)
        except OSError:
            pass
        os.replace(tmp_path, hosts_path)

        if domains:
            log("已成功写入 %d 条屏蔽规则到 %s" % (len(domains), hosts_path), "✓")
        else:
            log("已从 %s 移除 Adobe 屏蔽规则（恢复原状）" % hosts_path, "✓")
    except PermissionError:
        log("权限不足，无法修改 %s。" % hosts_path, "✗")
        print("    → %s" % permission_tip())
        sys.exit(1)
    except FileNotFoundError:
        log("找不到 hosts 文件：%s" % hosts_path, "✗")
        sys.exit(1)


def flush_dns():
    """刷新系统 DNS 缓存。"""
    system = platform.system()
    try:
        if system == "Windows":
            subprocess.run(["ipconfig", "/flushdns"], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif system == "Darwin":
            subprocess.run(["dscacheutil", "-flushcache"], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["killall", "-HUP", "mDNSResponder"], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            log("未知系统 %s，跳过 DNS 刷新" % system, "!")
            return
        log("DNS 缓存已刷新", "✓")
    except subprocess.CalledProcessError as exc:
        log("刷新 DNS 缓存失败：%s（请确认已使用管理员/sudo 权限运行）" % exc, "!")


# --------------------------------------------------------------------------- #
# Adobe 正版验证后台服务 (AGS / AGM) 清理
# --------------------------------------------------------------------------- #

def clean_ags():
    """停止并移除 Adobe 正版验证后台服务（存在性检查后再操作，不报错）。"""
    system = platform.system()

    if system == "Darwin":
        plist = Path("/Library/LaunchDaemons/com.adobe.agsservice.plist")
        gcc_client = Path("/Library/Application Support/Adobe/AdobeGCClient")

        if not plist.exists() and not gcc_client.exists():
            log("未检测到 Adobe 正版验证服务（AGS），无需清理", "✓")
            return

        # 停止并卸载 launchd 服务
        if plist.exists():
            try:
                subprocess.run(["launchctl", "bootout", "system/com.adobe.agsservice"],
                               check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                subprocess.run(["launchctl", "unload", "-w", str(plist)],
                               check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception:
                pass
            try:
                plist.unlink()
                log("已移除 %s" % plist, "✓")
            except PermissionError:
                log("权限不足，无法删除 %s" % plist, "✗")
                print("    → %s" % permission_tip())
                return
            except OSError as exc:
                log("删除 %s 失败：%s" % (plist, exc), "!")

        # 删除 AdobeGCClient 目录
        if gcc_client.exists():
            try:
                _remove_tree(gcc_client)
                log("已移除 %s" % gcc_client, "✓")
            except PermissionError:
                log("权限不足，无法删除 %s" % gcc_client, "✗")
                print("    → %s" % permission_tip())
            except OSError as exc:
                log("删除 %s 失败：%s" % (gcc_client, exc), "!")

        log("AGS 正版验证服务清理完成", "✓")

    elif system == "Windows":
        services = ["AGSService", "AGMService"]
        removed = 0
        for svc in services:
            # 先查询服务是否存在
            exists = subprocess.run(
                ["sc", "query", svc],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            ).returncode == 0
            if not exists:
                log("未检测到服务 %s，跳过" % svc, "•")
                continue
            try:
                subprocess.run(["sc", "stop", svc],
                               check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                subprocess.run(["sc", "config", svc, "start=", "disabled"],
                               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                log("已停止并禁用服务 %s" % svc, "✓")
                removed += 1
            except subprocess.CalledProcessError as exc:
                log("处理服务 %s 失败：%s" % (svc, exc), "!")
        if removed == 0:
            log("未检测到 Adobe 正版验证服务（AGS / AGM），无需清理", "✓")
        else:
            log("AGS 正版验证服务清理完成", "✓")
    else:
        log("未知系统 %s，跳过 AGS 清理" % system, "!")


def _remove_tree(path):
    """递归删除目录。"""
    shutil.rmtree(path)


# --------------------------------------------------------------------------- #
# 代理检测与 Clash / Mihomo 规则片段生成
# --------------------------------------------------------------------------- #

def detect_proxy_ports():
    """探测常见本地代理端口是否在监听，返回命中的端口列表。"""
    hits = []
    for port in PROXY_PORTS:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(0.3)
        try:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                hits.append(port)
        except OSError:
            pass
        finally:
            sock.close()
    return hits


def detect_proxy_processes():
    """检测常见代理进程是否在运行，返回命中的进程名列表。"""
    hits = set()
    try:
        if platform.system() == "Windows":
            out = subprocess.run(["tasklist"], capture_output=True, text=True,
                                 check=False).stdout
            lines = out.splitlines()
            names = [l.split()[0] for l in lines if l.strip()]
        else:
            out = subprocess.run(["ps", "-ax", "-o", "comm="], capture_output=True,
                                 text=True, check=False).stdout
            names = [os.path.basename(l.strip()) for l in out.splitlines()]
        for name in names:
            low = name.lower()
            for kw in PROXY_PROC_KEYWORDS:
                if kw in low:
                    hits.add(name)
                    break
    except Exception:
        pass
    return sorted(hits)


def detect_proxy():
    """综合检测是否有代理在运行，返回 (ports, processes)。"""
    return detect_proxy_ports(), detect_proxy_processes()


def build_clash_yaml(domains):
    """生成 Clash / Mihomo rule-provider 格式（behavior: classical）的规则片段。

    文件格式与 a-dove-is-dumb 的 clash.yaml 相同（payload 列表），
    可直接作为 rule-provider 引用：
        rule-providers:
          adobe-block:
            type: file
            behavior: classical
            path: ./adobe_block_rules.yaml
        rules:
          - RULE-SET,adobe-block,REJECT
    """
    lines = [
        "# ============================================================",
        "# fuck.py — Clash / Mihomo 规则片段（Adobe 后台验证 & 遥测屏蔽）",
        "# 代理接管 DNS 时本地 hosts 会失效，请把本文件作为 rule-provider",
        "# 引用（behavior: classical），或在 rules: 段里用 RULE-SET 加载：",
        "#",
        "#   rule-providers:",
        "#     adobe-block:",
        "#       type: file",
        "#       behavior: classical",
        "#       path: ./adobe_block_rules.yaml",
        "#   rules:",
        "#     - RULE-SET,adobe-block,REJECT",
        "#",
        "# 也可以直接展开为 rules: 条目：把下面每个 '  - ' 行头部",
        "# 'DOMAIN,xxx' 变为 'DOMAIN,xxx,REJECT' 即可。",
        "# ============================================================",
        "payload:",
    ]
    # 1) 精确域名（DOMAIN）
    for d in domains:
        lines.append("  - DOMAIN,%s" % d)
    # 2) 随机子域名正则拦截（实测规则源中 99% 以上是这类结构）
    lines.extend([
        "  # ↓ 正则拦截随机子域名（解决子域名轮换绕过）",
        r"  - DOMAIN-REGEX,^[a-z\d]{10}\.adobe\.io$",
        r"  - DOMAIN-REGEX,^[a-z\d]{8,12}\.adobestats\.io$",
        r"  - DOMAIN-REGEX,^[a-z\d]{8,12}\.[a-z\d]{5}\.adobestats\.io$",
        r"  - DOMAIN-REGEX,^wildcard\.[a-z\d]{5}\.adobestats\.io$",
        r"  - DOMAIN-REGEX,^[a-z\d]{8,12}\.[a-z\d]{5}\.hstatic\.io$",
    ])
    return "\n".join(lines) + "\n"


def write_clash_yaml(domains):
    """在当前目录写出一份可直接导入的 Clash/Mihomo 规则片段。"""
    path = Path.cwd() / CLASH_YAML_NAME
    try:
        path.write_text(build_clash_yaml(domains), encoding="utf-8")
        log("已生成代理规则片段：%s（共 %d 条）" % (path, len(domains)), "✓")
        return path
    except OSError as exc:
        log("写入 %s 失败：%s" % (path, exc), "!")
        return None


def proxy_hint(domains):
    """若检测到代理，打印醒目提示并生成 Clash 规则文件。"""
    ports, procs = detect_proxy()
    if not ports and not procs:
        log("未检测到常见本地代理，hosts 已足够生效", "✓")
        return

    print()
    print("=" * 64)
    print("⚠️  检测到本机正在运行代理程序，本地 hosts 可能被代理接管 DNS 绕过！")
    if ports:
        print("    监听的常见代理端口: %s" % ", ".join(str(p) for p in ports))
    if procs:
        print("    检测到的代理进程  : %s" % ", ".join(procs))
    print("    → 已自动生成 %s，请把它导入 / 合并到你的 Clash / Mihomo 配置中。" % CLASH_YAML_NAME)
    print("    → 或者关闭代理的 TUN 模式 / 系统代理后再验证 hosts 是否生效。")
    print("=" * 64)
    print()

    write_clash_yaml(domains)


# --------------------------------------------------------------------------- #
# 交互辅助
# --------------------------------------------------------------------------- #

def ask_yes_no(prompt, default=False):
    """在终端询问 y/n 问题（无交互环境自动返回默认值）。"""
    if not sys.stdin.isatty():
        return default
    suffix = " [Y/n] " if default else " [y/N] "
    try:
        ans = input(prompt + suffix).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return default
    if not ans:
        return default
    return ans in ("y", "yes", "是")


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #

def require_supported_os():
    """确认当前系统受支持，否则给出提示并退出。"""
    if platform.system() not in ("Windows", "Darwin"):
        log("本脚本仅支持 Windows 与 macOS，当前系统: %s" % platform.system(), "✗")
        sys.exit(1)


def require_admin():
    """修改 hosts 前确认具备管理员 / root 权限，否则给出对应提权提示并退出。"""
    if not is_admin():
        log("权限不足：需要管理员权限才能修改 hosts 与刷新 DNS。", "✗")
        print("    → %s" % permission_tip())
        sys.exit(1)


def do_restore():
    """--restore：清理脚本写入的所有规则并刷新 DNS。"""
    log("开始还原：移除 hosts 中的 Adobe 屏蔽区块")
    require_admin()
    write_hosts([])
    flush_dns()
    log("还原完成。", "✓")


def do_apply(args):
    """默认流程：拉取规则 → 写入 hosts → 刷新 DNS → 代理检测 → 可选 AGS 清理。"""
    log("开始更新 Adobe 屏蔽规则（%s）" % ("离线模式" if args.offline else "在线模式"))
    log("当前系统: %s" % platform.platform())
    require_admin()

    domains, stats = build_domain_set(offline=args.offline)

    # 统计与进度日志
    log("规则来源: %s" % stats["source"], "•")
    log("收集域名总数（去重后）: %d" % stats["remote_total"], "•")
    if stats["whitelist_removed"]:
        log("白名单过滤（保护官网）: 已剔除 %d 条" % stats["whitelist_removed"], "•")
    else:
        log("白名单过滤（保护官网）: 未发现需要剔除的域名", "•")
    log("最终写入总数: %d" % stats["final_total"], "•")

    if not domains:
        log("没有可用域名，中止。", "✗")
        sys.exit(1)

    write_hosts(domains)
    flush_dns()

    # 代理检测与规则片段生成
    proxy_hint(domains)

    # AGS 清理：--clean-ags 直接执行；--no-ags-prompt 跳过；否则交互询问
    if args.clean_ags:
        log("正在清理 Adobe 正版验证后台服务 (AGS) ...")
        clean_ags()
    elif args.no_ags_prompt:
        log("已跳过 AGS 清理（可稍后用 --clean-ags 执行）", "•")
    elif ask_yes_no("是否同时停止并移除 Adobe 正版验证后台服务 (AGS / AGM)？", default=True):
        clean_ags()
    else:
        log("已跳过 AGS 清理（可稍后用 --clean-ags 执行）", "•")

    log("全部完成！建议重启 Adobe 应用后验证弹窗是否消失。", "✓")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="fuck.py",
        description="跨平台屏蔽 Adobe 后台正版验证与遥测弹窗（Windows / macOS）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例:\n"
            "  sudo python3 fuck.py              拉取最新规则 + 写入 hosts + 刷新 DNS\n"
            "  sudo python3 fuck.py --offline    仅使用内置规则（不联网）\n"
            "  sudo python3 fuck.py --restore    一键清理脚本写入的规则并刷新 DNS\n"
            "  sudo python3 fuck.py --clean-ags  额外清理 Adobe 正版验证后台服务\n"
        ),
    )
    parser.add_argument("--offline", action="store_true",
                        help="仅使用内置规则更新，不联网拉取")
    parser.add_argument("--restore", action="store_true",
                        help="一键清理脚本写入的所有规则并刷新 DNS")
    parser.add_argument("--clean-ags", action="store_true",
                        help="停止并移除 Adobe 正版验证后台服务 (AGS / AGM)")
    parser.add_argument("--no-ags-prompt", action="store_true",
                        help="屏蔽时不询问是否清理 AGS")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)

    # 参数互斥检查
    if args.restore and args.offline:
        log("--restore 与 --offline 不能同时使用", "✗")
        return 2

    require_supported_os()

    if args.restore:
        do_restore()
        return 0

    do_apply(args)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已取消。")
        sys.exit(130)
