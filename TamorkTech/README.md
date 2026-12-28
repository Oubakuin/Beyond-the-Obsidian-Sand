这里并非文章，而是一些……codex改造插件。

- [Citrus](Citrus/)（紫柚 · 监控阀）查看额度、上下文和 Token 用量。
- [Guaiac](Guaiac/)（绿檀 · Antigravity）通过本机 Antigravity CLI 对话。
- [Almr](Almr/)（青榆 · Dsh）通过本机 DeepSeek Harness 对话，目录可直接注册为本地插件市场。

目录名、插件 ID 和 MCP 服务名一致，区分大小写。使用本地插件市场时，将对应目录放入市场的 `plugins/` 下，在 `.agents/plugins/marketplace.json` 中登记同名插件，并按各自的 README 配置启动路径。更名后需重新安装插件并重新打开 Codex。
