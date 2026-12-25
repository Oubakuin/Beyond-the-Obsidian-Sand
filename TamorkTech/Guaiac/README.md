# 绿檀 · Antigravity

Codex MCP App 插件源码。插件 ID 为 `Guaiac`，中文显示名保持为「绿檀 · Antigravity」。

运行需要 Python。安装时将 .mcp.json 中的 server.py 改为插件目录下 server.py 的绝对路径，并按需指定 Python 可执行文件。

Antigravity 会话需要 AgentTools 中的 PowerShell 和 agy 启动器。通过 AGENT_TOOLS 指定工具目录，OASPACE 指定默认工作目录。

每个新会话默认开启自动审批，包括文件修改和命令执行。优先允许一次，只有长期允许时会选择长期允许。没有明确允许选项时需手动处理。顶部可关闭当前会话的自动审批，重新开启会立即处理待审批请求。
执行过程默认折叠，展开可查看工具调用、思考和审批记录。正文和错误信息单独显示。
