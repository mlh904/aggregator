# 聚合搜索站（Aggregator）

茉莉的网盘资源聚合搜索站。一个搜索框搜多个来源，**纯 Python 标准库实现，零第三方依赖**，单进程跑在服务器上。

## 部署

服务器端直接跑，不走容器：

```bash
cd /data/home/aggregator
./start.sh          # pkill 检查 + nohup 启动，日志写入 server.log
```

访问端口 **8899**。`start.sh` 是幂等的：已经在跑就直接退出，不会重复起进程。

停止：

```bash
pkill -f '/data/home/aggregator/server.py'
```

## 配置

### `tmdb_key.txt`（不随仓库分发）

TMDB API Key，一行纯文本。**该文件在 `.gitignore` 中，不会提交到仓库**，需要自行创建：

```bash
echo '你的TMDB_API_KEY' > tmdb_key.txt
chmod 600 tmdb_key.txt
```

也支持通过环境变量 `TMDB_API_KEY` 提供，优先级低于文件。

### `sites.json`

常用站点列表，数组形式，每项含 `name`、`url`、`note`。

### `yisou_cookie.txt`（可选）

易搜站点的会话 Cookie。文件不存在时会自动降级，不影响其它来源。

## API

| 端点 | 说明 |
|---|---|
| `GET /` | 搜索页面（HTML 内嵌在 server.py 中） |
| `GET /api/search` | 聚合搜索，参数 `kw` |
| `GET /api/pansou` | 盘搜，参数 `kw` |
| `GET /api/pansou/share` | 盘搜详情，参数 `id` |
| `GET /api/inme` | INME 查询，参数 `kw` |
| `GET /api/suggest` | 搜索建议，参数 `kw` |
| `GET /api/pinglian` | 频链查询，参数 `kw` |
| `GET /api/daily` | 每日榜单 |
| `GET /api/hot` | 热门 |
| `GET /api/sites` | 站点列表 |

## 文件说明

| 文件 | 说明 |
|---|---|
| `server.py` | 主程序，约 1450 行。HTTP 服务、各来源抓取、HTML 页面全部在此 |
| `pinglian_fetch.py` | 频链抓取辅助模块 |
| `sites.json` | 站点配置 |
| `start.sh` | 启动脚本（幂等） |
| `docs_snapshot.json` | 文档快照数据（约 1.2MB） |
| `inme_index.json` | INME 索引 |

## 说明

数据来源为第三方公开站点，仅做聚合跳转。请遵守各站点使用条款，自负使用责任。
