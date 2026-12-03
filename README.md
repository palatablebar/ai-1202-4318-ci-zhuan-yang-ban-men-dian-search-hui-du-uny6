> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 瓷砖样板门店搜索灰度

建材商品目录维护员处理建材门店瓷砖样板查找日志，服务给出按复核证据与门店样本量决定的检索版本。适用记录、词典及运营事件存放在本地 SQLite 文件中。查询响应包含对象修订号与处置原因。

## 运行与核对

```bash
PYTHONPATH=src python3 -m tilecanary demo
python3 -m unittest
```

`demo` 使用临时台账，输出 `normal`、`degraded`、`updated` 与 `restored` 四个阶段。`initial_import.quarantine` 给出异常行号。`versions` 对应本次使用的词典、索引和业务裁决版号。`business_result` 是建材商品目录维护员需要读取的结果。

## 常用命令

```bash
PYTHONPATH=src python3 -m tilecanary bootstrap
PYTHONPATH=src python3 -m tilecanary status
```

`bootstrap` 把随附数据写入空台账。`find-swatch --input 文件` 读取一条 JSON 查询，`import`、`publish`、`rollback`、`signal` 接受同样的输入方式。`--input -` 从标准输入读取。请求结构见 [接口与数据说明](docs/SPEC.md)。

## 门店饰面生效版本单

`sheet` 子命令复用同一个 `find-swatch` 查询链路（HTTP 即 `POST /api/find-swatch`），按 `facts.branch` + `facts.finish` 出一张带版号、名次、对象修订号与召回计数的生效版本单：

```bash
PYTHONPATH=src python3 -m tilecanary --db state/catalog.sqlite3 bootstrap
PYTHONPATH=src python3 -m tilecanary --db state/catalog.sqlite3 sheet \
  --branch north --finish matte --query '查 素面板' --at 1796176800 \
  --request sheet-north-matte
# 也可用 --input sheet.json，请求体与 find-swatch 完全一致；--input - 读标准输入
```

词项似然比的背景词频与每路名次只在该 `(门店, 饰面)` 的当前生效目录切片内重估：

- 两张单之间只增撤**别店或异饰面**样板时，同一输入的名次、分数、`retrieval_paths` 与渲染计数保持一致，大店上新的连锁高频词不会带偏新店。
- 本店本饰面样板发布或撤回后，下一张单随新发布版号重建切片词频；撤回样板不在新版目录中，随即退出结果。
- 只搜短工艺代号（如 `GY-07`、`TF_12`、`工01`）时，正文未写代号但标签按片段对得上的合规版本同样进榜，标签证据计入 `matched` 与 `metrics.query_coverage`。
- 跨店/异饰面候选仍进入总候选流，由业务裁决记录 `STORE_OR_FINISH_MISMATCH`，保证 `metrics.considered = eligible + withheld` 可对账。

该约束由 `tests/test_effective_sheet.py` 回归。

## 启动服务

```bash
docker compose up -d --build
docker compose exec -T app python3 -m tilecanary bootstrap
curl -fsS http://127.0.0.1:18217/healthz
curl -fsS http://127.0.0.1:18217/routes
```

本机可执行 `PYTHONPATH=src python3 -m tilecanary serve`。HTTP 维护端点使用环境变量 `SERVICE_OPERATOR_TOKEN`，其他已配置身份使用各自的令牌。示例查询存于 `sample_data/swatch-inventory.json` 的 `normal` 字段。测试可用 Python 3.11 自带的 `unittest`，已有 pytest 的环境也可直接执行 `pytest -q`。
