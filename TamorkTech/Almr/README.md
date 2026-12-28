# 青榆 · Dsh（Almr）

青榆 · Dsh 是独立的 Codex MCP App，使用本机 DeepSeek Harness 的 ACP 会话。面板沿用绿檀（Guaiac）的对话与输入区布局，可与绿檀一起安装。

1. 在 Codex 打开「青榆 · Dsh」。首次加载时，面板会检测启动器并创建 ACP 会话。
2. 从右上角「设置」选择「配置 API Key」。浏览器将打开 DeepSeek Harness 的本地 Web 界面。在「设置 → 模型」保存 DeepSeek API Key。
3. 回到面板点「检查连接」。探测会在同一 ACP 进程中用独立会话发送一条简短消息，使用面板当前选择的模型和思考强度，可能产生少量 API 费用。收到模型回复后显示「模型已连接」。
4. 选择工作目录后即可对话。Enter 发送，Shift + Enter 换行。文件以 ACP 文件引用传递，取决于 dsh 是否能访问对应路径。工具审批默认手动处理。勾选工作目录旁的「自动审批」后，本次对话的工具请求会自动批准一次，包括执行命令和修改文件。新建或恢复对话时，开关会复位。生成时，发送按钮原位切换为「停止」。

「执行过程」默认折叠。展开后可逐条查看命令和工具的状态、参数，以及 Dsh 返回的文本输出。同一条命令的状态更新会合并到原记录。每轮对话中的工具失败和模型请求错误归入「执行错误 · N 次」，展开可查看详情。

ACP 和官方 Web 进程使用同一个 `DSH_HOME`。凭据由 dsh 的官方设置管理。切换工作目录或重新检测时会重建会话，并关闭插件启动的官方设置。历史栏可按工作目录筛选和恢复 Dsh 的 ACP 会话。恢复时 Dsh 保留旧上下文，面板从下一条消息起显示。模型列表来自 Dsh，可在会话中点击「刷新模型」重新读取。

顶栏提供「新建对话」和「压缩上下文」。「会话 ···」中的「彻底删除对话」需要确认，会用 Dsh 原生删除服务移除当前会话及其关联的子会话，再留在同目录的新对话中。压缩和彻底删除由本机 npm 版 Dsh 的原生服务提供，使用 `dsh.exe` 或 `dsh.cmd` 直连 ACP 时，这两个入口不可用。

历史栏默认隐藏启动或切换时生成的空白对话，以及连接测试记录。勾选「显示空白和测试记录」可查看这些条目。点击历史条目右侧的「×」并确认，即可直接删除该条记录，当前对话会保留。新版连接检查会在测试结束后清理它创建的会话。

## 安装

在 Windows 上准备 Python 3.11 或更新版本（含 Tkinter）及 Node.js。当前锁定的 `@deepseek-ai/dsh` 版本为 `0.4.0-rc.1`，要求 Node.js `^24.22.3` 或 `>=26.13.1`。在含有 `.agents/plugins/marketplace.json` 的 Almr 目录中运行以下命令。npm 会把 Dsh 和它的依赖装入插件的 `runtime/dsh/node_modules`。

```powershell
npm ci --prefix .\plugins\Almr\runtime\dsh
codex plugin marketplace add (Get-Location).Path
codex plugin add Almr@Almr
```

重新打开 Codex，在侧栏打开「青榆 · Dsh」。安装后的插件目录位于 Codex 配置目录下的 `plugins/cache/Almr/Almr/0.1.0`，可通过 [MCP 配置](plugins/Almr/.mcp.json) 查看启动入口。插件优先使用包内的 Dsh 和 Node.js，若没有内置 Node.js，则使用 PATH 上的 Node.js。使用已有 Dsh 安装时，可在 MCP 环境中用 `ALMR_DSH` 指定启动器的绝对路径，用 `ALMR_DSH_NODE` 指定运行 npm 版 Dsh 的 Node.js。直接使用 `dsh.exe` 或 `dsh.cmd` 时，部分依赖 npm 版的会话操作不可用。

已有 Dsh 凭据或历史时，在 MCP 环境中把 `DSH_HOME` 指向原数据目录，供 ACP 和官方 Web 设置共用。`ALMR_CWD` 可指定面板的默认工作目录，缺省使用当前用户的主目录。仓库提供插件源码、图标和 npm 锁文件。

[DeepSeek Harness CLI](https://github.com/deepseek-ai/deepseek-harness/blob/main/apps/cli/README.md) · [ACP 接口](https://github.com/deepseek-ai/deepseek-harness/blob/main/packages/acp/acp/README.md)
