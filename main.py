import os
import platform
import subprocess
import sys
from pathlib import Path

START_TAG = "# Block Adobe Verification"
END_TAG = "# End Block Adobe Verification"

BLOCK_DOMAINS = [
    "ic.adobe.io",
    "cc-api-data.adobe.io",
    "adobestats.io",
    "adobegenuine.com",
    "adobedtm.com",
]


def get_hosts_path() -> Path:
    system = platform.system()
    if system == "Windows":
        return (
            Path(os.environ.get("SystemRoot", r"C:\Windows"))
            / "System32"
            / "drivers"
            / "etc"
            / "hosts"
        )
    elif system == "Darwin":
        return Path("/etc/hosts")
    else:
        raise OSError(f"不支持的操作系统: {system}")


def flush_dns():
    system = platform.system()
    try:
        if system == "Windows":
            subprocess.run(["ipconfig", "/flushdns"], check=True)
        elif system == "Darwin":
            subprocess.run(["dscacheutil", "-flushcache"], check=True)
            subprocess.run(["killall", "-HUP", "mDNSResponder"], check=True)
        print("[✓] DNS 缓存已刷新")
    except subprocess.CalledProcessError as e:
        print(f"[!] 刷新 DNS 缓存失败，请确认已使用管理员/sudo权限运行: {e}")


def remove_existing_block(content: str) -> str:
    lines = content.splitlines()
    cleaned_lines = []
    skip = False
    for line in lines:
        stripped = line.strip()
        if stripped == START_TAG:
            skip = True
            continue
        if stripped == END_TAG:
            skip = False
            continue
        if not skip:
            cleaned_lines.append(line)
    # 清理末尾多余空行
    while cleaned_lines and not cleaned_lines[-1].strip():
        cleaned_lines.pop()
    return "\n".join(cleaned_lines)


def update_hosts(restore: bool = False):
    hosts_path = get_hosts_path()
    try:
        raw_content = hosts_path.read_text(encoding="utf-8")
        cleaned_content = remove_existing_block(raw_content)

        if restore:
            final_content = cleaned_content + "\n"
            hosts_path.write_text(final_content, encoding="utf-8")
            print(f"[✓] 已从 {hosts_path} 移除 Adobe 屏蔽规则")
        else:
            rules = [f"0.0.0.0 {domain}" for domain in BLOCK_DOMAINS]
            block_text = "\n\n" + "\n".join([START_TAG, *rules, END_TAG]) + "\n"
            final_content = cleaned_content + block_text
            hosts_path.write_text(final_content, encoding="utf-8")
            print(f"[✓] 已成功写入 {len(BLOCK_DOMAINS)} 条屏蔽规则到 {hosts_path}")

        flush_dns()

    except PermissionError:
        system = platform.system()
        tip = (
            "请右键以【管理员身份运行】终端"
            if system == "Windows"
            else "请使用 sudo python3 block_adobe.py 运行"
        )
        print(f"[✗] 权限不足，无法修改 {hosts_path}。{tip}")
        sys.exit(1)


if __name__ == "__main__":
    # 传入 --restore 参数可一键还原 hosts
    is_restore = "--restore" in sys.argv
    update_hosts(restore=is_restore)
