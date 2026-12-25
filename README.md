fk_adobe

告别繁琐配置，一行命令一键屏蔽 Windows / macOS 上的 Adobe 后台正版验证与弹窗，自动刷新 DNS 缓存，同时保留对 www.adobe.com 官网的正常访问。

一键使用


1. 屏蔽弹窗

macOS（终端执行）：
bash
sudo python3 fuck.py
请谨慎使用此类代码。
Windows（管理员权限运行 CMD / PowerShell）：
powershell
python fuck.py
请谨慎使用此类代码。

2. 一键还原

macOS：
bash
sudo python3 fuck.py --restore
请谨慎使用此类代码。
Windows（管理员权限）：
powershell
python fuck.py --restore
请谨慎使用此类代码。

特点

• 零依赖：纯 Python 3 标准库，开箱即用。
• 自动生效：自动识别系统 hosts 路径并刷新 DNS 缓存。
• 干净无残留：自动去重更新，随时 --restore 恢复原状。

注意

• 若开启了 Clash / Surge 等代理软件（尤其是 TUN 模式），本地 hosts 可能会被代理绕过，请在代理规则中直接拦截 adobe.io 与 adobestats.io。
• 如需增删屏蔽域名，直接编辑 fuck.py 中的 BLOCK_DOMAINS 列表后重新运行即可。
