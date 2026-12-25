# 证保经营分析工作台

证券业务模式（企划口径）经营分析看板，面向分公司/项目/券商多维业绩、人力、产品与督导追踪。

## 技术栈

FastAPI + SQLite + 原生 HTML/JS + ECharts。免鉴权，内网访问，默认端口 `23456`。

## 启动

```bash
pip install -r requirements.txt
./run.sh
# 或指定端口：PORT=23456 ./run.sh
```

浏览器访问 `http://<host>:23456`。数据库为空时自动导入 `excel/` 目录下的固定表头 Excel 文件（该目录及原始业务数据不纳入本代码仓库）。

## 目录结构

| 路径 | 职责 |
|---|---|
| `backend/api/` | 统一 API 路由与响应封装 |
| `backend/validators/` | 固定表头与数据校验 |
| `backend/etl/` | Excel 导入、清洗与落库 |
| `backend/metrics/` | 指标公式与查询（公式集中在后端，前端不重复实现） |
| `backend/db/` | SQLite 连接与表结构 |
| `backend/static/` | 单页展示（HTML / CSS / JS / ECharts） |
| `docs/reference/` | 技术基准与环境指南 |

## 数据口径

金额按「分」存整数；保费分期交、折算、年化规保三口径；人力表按「年月+工号」整月覆盖并跳过「小计」行。详见 `docs/reference/参考基准-经营分析模板.md`。
