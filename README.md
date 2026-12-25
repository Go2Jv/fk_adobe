fk_adobe
========

告别繁琐配置，一行命令一键屏蔽 Windows / macOS 上的 Adobe 后台正版验证与弹窗，自动刷新 DNS 缓存，同时保留对 www.adobe.com 官网的正常访问。

特点
----

- **零依赖**：纯 Python 3 标准库，开箱即用。
- **在线同步规则源**：自动从社区长期维护的 Adobe 屏蔽规则源
  （[a-dove-is-dumb](https://github.com/ignaciocastro/a-dove-is-dumb) 等）拉取最新域名列表，
  超时 5 秒自动降级到内置保底列表。
- **自动解析 / 去重 / 排序**：过滤注释、空行，白名单保护
  `www.adobe.com`、`adobe.com`、`helpx.adobe.com` 不被误伤。
- **子域名轮换免疫**：自动生成 Clash / Mihomo 规则片段，用正则拦截随机子域名
  （如 `^[a-z\d]{10}\.adobe\.io$`）。
- **代理环境友好**：检测到本机正在运行 Clash / Mihomo / Surge / v2rayN 等代理时，
  在脚本执行完毕后输出醒目提示，并在当前目录生成可直接导入的 `adobe_block_rules.yaml`。
- **可选清理正版验证服务**：`--clean-ags` 停止并移除 AGS / AGM 后台服务。
- **干净无残留**：自动去重更新，随时 `--restore` 恢复原状（同时兼容清理 v1 旧版标记）。

一键使用
--------

### 1. 屏蔽弹窗（默认：拉取最新规则 + 写入 hosts + 刷新 DNS）

macOS（终端执行）：

```bash
sudo python3 fuck.py
```

Windows（管理员权限运行 CMD / PowerShell）：

```powershell
python fuck.py
```

### 2. 离线模式（仅用内置规则，不联网）

```bash
sudo python3 fuck.py --offline
```

### 3. 一键还原（清理脚本写入的所有规则并刷新 DNS）

macOS：

```bash
sudo python3 fuck.py --restore
```

Windows（管理员权限）：

```powershell
python fuck.py --restore
```

### 4. 清理 Adobe 正版验证后台服务 (AGS / AGM)

```bash
sudo python3 fuck.py --clean-ags
```

macOS 会停止并移除 `/Library/LaunchDaemons/com.adobe.agsservice.plist`
与 `/Library/Application Support/Adobe/AdobeGCClient`；
Windows 会停止并禁用 `AGSService` 和 `AGMService` 系统服务。
默认流程结束时也会询问是否清理（可用 `--no-ags-prompt` 跳过询问）。

命令行参数
----------

| 参数 | 说明 |
| --- | --- |
| （无） | 拉取最新列表 + 写入 hosts + 刷新 DNS |
| `--offline` | 仅使用内置规则更新，不联网拉取 |
| `--restore` | 一键清理脚本写入的所有规则并刷新 DNS |
| `--clean-ags` | 停止并移除 Adobe 正版验证后台服务 (AGS / AGM) |
| `--no-ags-prompt` | 屏蔽时不询问是否清理 AGS |

代理环境提示
------------

若开启了 Clash / Mihomo / Surge 等代理软件（尤其是 TUN 模式），本地 hosts 可能被代理绕过。
脚本会自动检测常见的本地代理端口（7890 / 7897 / 1080 / 10808 / 6152 等）和代理进程，
并在当前目录生成 `adobe_block_rules.yaml`（Clash / Mihomo rule-provider 格式，`behavior: classical`）：

```yaml
rule-providers:
  adobe-block:
    type: file
    behavior: classical
    path: ./adobe_block_rules.yaml
rules:
  - RULE-SET,adobe-block,REJECT
```

文件内包含所有精确域名（`DOMAIN,xxx`）以及正则拦截随机子域名的规则
（`DOMAIN-REGEX,^[a-z\d]{10}\.adobe\.io$` 等），用于解决代理接管 DNS 导致本地 hosts 失效的问题。

规则源
------

- <https://github.com/ignaciocastro/a-dove-is-dumb> — 主规则源（list.txt），
  附带官方短链与 jsDelivr 镜像。
- <https://github.com/Ruddernation-Designs/Adobe-URL-Block-List> — 备用规则源。

所有规则源均设置 5 秒超时，任一失败自动降级到下一个 / 内置保底列表。

注意
----

- 首次运行若提示权限不足，macOS 请用 `sudo`，Windows 请以管理员身份运行终端。
- 如需增删屏蔽域名，直接编辑 `fuck.py` 中的 `BUILTIN_DOMAINS` 列表即可。
