# game-api-sync MCP Server

IDE Agent 通过 MCP 调用 ECS / 本地脚本，无需手写 HTTP Body。

## M1 已提供的 tools

| Tool | 作用 |
|------|------|
| `refresh_cache` | `POST /jobs/refresh-cache` |
| `get_snapshot` | `GET /api/snapshot` |
| `api_compare` | 调用 `scripts/run_compare.py` 逻辑（glob + alias + scoped） |

## 环境变量

在 **MCP 进程**上配置（勿写入 Skill / 仓库明文）：

```bash
export API_SYNC_BASE=http://120.27.249.20
export API_SYNC_TOKEN=your_token_here
export GAME_REPO_ROOT=/path/to/game-repo   # api_compare 默认仓库根
```

## 安装与运行

```bash
pip install -r mcp-server/requirements.txt
# 从中央仓根目录：
python mcp-server/server.py
```

## Cursor 配置示例

`~/.cursor/mcp.json`（或项目 `.cursor/mcp.json`）：

```json
{
  "mcpServers": {
    "game-api-sync": {
      "command": "python",
      "args": ["/absolute/path/to/game-api-sync/mcp-server/server.py"],
      "env": {
        "API_SYNC_BASE": "http://120.27.249.20",
        "API_SYNC_TOKEN": "your_token_here",
        "GAME_REPO_ROOT": "/absolute/path/to/client-or-server-repo"
      }
    }
  }
}
```

## 本地离线对比（fixtures）

```bash
python scripts/run_compare.py \
  --module 战斗 --repo client \
  --repo-root . \
  --registry config/wiki-registry.yaml \
  --paths Assets/Battle/Proto.cs \
  --snapshot tests/fixtures/battle_snapshot.json \
  --no-refresh
```

（需自行把 fixture 文件放到对应路径，或见 `tests/test_run_compare.py`。）
