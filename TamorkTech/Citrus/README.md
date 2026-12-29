# 紫柚 · 监控阀

Codex MCP App 插件源码。插件 ID 为 `Citrus`，中文显示名保持为「紫柚 · 监控阀」。

运行需要 Python。安装时将 .mcp.json 中的 server.py 改为插件目录下 server.py 的绝对路径，并按需指定 Python 可执行文件。

本地会话目录可通过 CODEX_HOME 指定。Antigravity 额度查询需要本机 AgentTools 中的 PowerShell 和 agy 启动器，可通过 AGENT_TOOLS 指定工具目录。

查询额度时，紫柚向启动器传入 `-NoConsoleWindow`，避免弹出控制台。请同步更新 `AGENT_TOOLS\agy\agy.ps1`。本目录提供启动器示例，默认将 AgentTools 的父目录作为 agy 的用户目录。已有自定义登录目录时，请保留原脚本的 `USERPROFILE` 设置。

## DeepSeek 余额

在青榆的官方模型设置中配置 DeepSeek API Key 后，可在紫柚面板中点击「查询余额」，查看可用总额、充值余额和赠金余额。

紫柚默认从 `AGENT_TOOLS\dsh\data\.credentials.yaml` 读取青榆的凭据。可通过 `DSH_HOME` 指定凭据目录。如未在文件中找到密钥，则读取 `DEEPSEEK_API_KEY` 环境变量。

面板按北京时间判断峰谷时段，以下一次切换的东京时间为显示时间。内置节假日日历覆盖 2026 年和 2027 年。
