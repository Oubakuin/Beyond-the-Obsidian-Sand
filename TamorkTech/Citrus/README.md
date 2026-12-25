# 紫柚 · 监控阀

Codex MCP App 插件源码。插件 ID 为 `Citrus`，中文显示名保持为「紫柚 · 监控阀」。

运行需要 Python。安装时将 .mcp.json 中的 server.py 改为插件目录下 server.py 的绝对路径，并按需指定 Python 可执行文件。

本地会话目录可通过 CODEX_HOME 指定。Antigravity 额度查询需要本机 AgentTools 中的 PowerShell 和 agy 启动器，可通过 AGENT_TOOLS 指定工具目录。

查询额度时，紫柚向启动器传入 `-NoConsoleWindow`，避免弹出控制台。请同步更新 `AGENT_TOOLS\agy\agy.ps1`。本目录提供启动器示例，默认将 AgentTools 的父目录作为 agy 的用户目录。已有自定义登录目录时，请保留原脚本的 `USERPROFILE` 设置。
