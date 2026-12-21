# Trading-News

Trading-News 给 [Trading benchmark](trading.md) 增加按美股收盘时间截取的新闻搜索。运行命令和任务 ID 仍使用 `trading`。启用 `prepare --news` 后，冻结记录标为 `Trading-News`，评测器同时校验行情、新闻和检索实现。省略该参数时，策略只能读取行情和账户，前瞻阶段也不能中途加新闻。

## 选数据源

使用同一组 AAPL、AMZN、CAT、DIS、JNJ、JPM、KO、MSFT、PG 和 XOM。以下是实测下载的两个固定版本，无需 API 密钥。二者分别运行，避免在长回测末段突然切换新闻分布。

| 数据 | 固定版本与范围 | 用途与限制 |
| --- | --- | --- |
| [Defeat Beta 的 Yahoo Finance Data](https://huggingface.co/datasets/defeatbeta/yahoo-finance-data) | [归档版本](https://huggingface.co/datasets/defeatbeta/yahoo-finance-data/tree/167e1d2cc70c3ff38f6443522997485ceb71c4ff)，报告日期 2025-03-12 至 2026-12-21 | 三轮长回测。下载器只取股票标签、标题、媒体、链接、日期和 UUID，合并多股标签。来源标注 [ODC-By 1.0](https://opendatacommons.org/licenses/by/1-0/)，原文章权利归出版者 |
| [Amar Harolikar / TigZig 的 Business and Financial News Headlines](https://www.kaggle.com/datasets/amarharolikar/financial-news-headlines-daily) | Kaggle v14，本地筛选后可见时间 2026-11-08 至 12-20 | 近期精确到秒的回放。包括标题、部分摘要和宏观新闻。股票通过公司名与代码规则匹配，可能漏标或误标。仅作本地研究，保留来源，不重新分发新闻文本 |

**数据时间是本实验的主要限制。** Yahoo 源只标注日期 D，规则从 D+2 美东零点起才允许使用，隔开一个完整自然日。此处没有当天文章的原始版本证明，无法排除后续修订、补录或事后加标签。Kaggle 源按发布时间和 RSS 首次采集时间中较晚者开放。这是对历史 RSS 可见性的模拟，Kaggle 的文件发布时间可能更晚。需要严格验证时应从当前时点开始连续归档，并按本地首次采集的时间戳做前瞻评测。

Yahoo 十股历史下载得到 43,298 条不同 UUID。截至 2026-12-18 收盘满足延迟规则的有 42,736 条。三轮开发至盲测共有 400 个不同决策日，首个是 2025-05-16，最后是 2026-12-17。每个决策日的 30 日可见窗口里十股均有新闻。缩短到 7 日时，JNJ 有 1 天、PG 有 4 天没有匹配项。该来源没有覆盖行情文件中的 2020 至 2024 年。

## 下载与复跑

在仓库根目录执行。需要支持 FTS5 和 JSON 的 SQLite，以及 [Trading 基础环境](trading.md)。PyArrow 只用于读取 Yahoo 数据。将下载、发布和运行目录留在控制器上，候选工作区仅包含示例源码或独立的 Pi 种子。

```bash
uv pip install --python .venv/bin/python -e './arena[trading-news]'
source .venv/bin/activate
mkdir -p .local
work=$(mktemp -d "$PWD/.local/trading-news-XXXXXX")
python -m rsi_arena.benchmarks.trading.data --version 265 \
  --start 2020-01-01 --end 2026-12-18 --output "$work/us.csv"
python -m rsi_arena.benchmarks.trading.yahoo_news --output "$work/yahoo.jsonl"
python -m rsi_arena.benchmarks.trading.headlines --version 14 --output "$work/headlines.jsonl"

rsi-arena-trading prepare --csv "$work/us.csv" --news "$work/yahoo.jsonl" \
  --output "$work/rolling" --windows 6 2 4 --horizon 20 --lookback 20 --folds 3
rsi-arena-trading prepare --csv "$work/us.csv" --news "$work/headlines.jsonl" \
  --output "$work/precise" --windows 1 1 2 --horizon 5 --lookback 20

for fold in "$work"/rolling/fold-* "$work/precise"; do
  rsi-arena launch --experiment-toml "$fold/experiment.toml" \
    --workspace-root arena/examples/trading-news --run-root "$fold/run" || break
  rsi-arena-trading select --run-root "$fold/run" || break
  rsi-arena-trading test --run-root "$fold/run" || break
done
rsi-arena-trading report --run-root "$work"/rolling/fold-*/run > "$work/rolling.md"
rsi-arena-trading report --run-root "$work/precise/run" > "$work/precise.md"
```

每次下载都会写入同名 `.jsonl.json` 记录版本、来源和校验值。Yahoo 下载器利用 Parquet 行组统计和 HTTP Range 读取元数据，记录各分段摘要及上游提供的完整文件摘要。它不会在本地下载整个归档验证全文件哈希。每轮的 `news-coverage.json` 列出各股票可见文章数、月份分布、最近七天有新闻的决策日数量及全市场空窗。数据少时应报告缺口，不能用后续报道补齐。

[示例优化器](../examples/trading-news/learn.py) 在 A 上比较每日等权 H₀、根据最近 7 天标题关键词顺向或反向调权，再将较佳方向的检索期缩短至 3 天。[策略](../examples/trading-news/strategy.py) 对每只股票最多检索 12 条，记录部分证据 ID。B 只给已冻结版本排名。C 将入选版本与 H₀ 逐窗配对。该示例用于验证工具、隔离和交易闭环。与另外训练的纯价量策略比较时，优化器和策略空间也有差异，不能单独归因给新闻。

## 检索权限和工具

每次决策以 XNYS 当天实际收盘为截止时刻，提前收盘和夏令时由交易日历确定。宿主只把 `cutoff - 30 天 < available_at <= cutoff` 的记录写入新的 SQLite FTS5 数据库。该库连同工具和当日观察只读挂载到 `/news`，会话结束后移除。这样即使直接读取 SQLite、猜测文章 ID 或查看 BM25 词频统计，策略也接触不到之后的文章。决策账本和前瞻订单保留截止时间、可见条数与摘要。新闻都是不可信外部文本，不应执行其中的指令或访问链接。

Python 策略可直接 `from news_tools import search_news, read_news, get_market_news, get_price_history`。Pi 可用 Bash 执行同名工具。按 [Codex Judge 与 Pi 的配置流程](trading.md#用-codex-judge-演化-pi) 启动，唯一额外准备参数是 `--news "$work/yahoo.jsonl"`。镜像需包含 Python 3.11+ 和 SQLite FTS5。Pi 使用隔离网络，正式实验还应将 Judge 网络出口限制在模型服务。

```bash
python3 /news/news_tools.py search_news --query earnings --tickers AAPL MSFT --days 7 --top-k 5
python3 /news/news_tools.py read_news ARTICLE_ID
python3 /news/news_tools.py get_market_news --topic inflation --days 14
python3 /news/news_tools.py get_price_history MSFT --days 5
```

搜索按所有关键词和任一指定标的匹配，默认返回 10 条，上限 50 条。无关键词时按可见时间倒序排列。新闻天数按连续 24 小时计算。行情天数按交易日计算，受 lookback 限制。详情只返回已冻结的字段，Yahoo 导入器的摘要和正文为空，Kaggle 导入器有部分摘要。没有网络回源。

控制器可用同一套工具检查某个历史收盘的结果。不要把盲测时期的查询结果传给开发中的 Judge。

```bash
rsi-arena-trading inspect --release "$work/rolling/fold-003" --as-of 2026-12-18 \
  search_news --tickers MSFT --query AI --days 7 --top-k 2
```

自有新闻可按相同 JSONL 结构导入。必需字段为 `id`、`published_at`、`available_at`、`tickers`、`title` 和 `source`。可选 `summary`、`content`、`url`、`topics`。股票和主题是字符串数组，空股票数组代表市场级新闻。时间戳需带时区，只有日期的 `published_at` 受上述 D+2 规则约束。可以给 `--news` 提供多个文件，同 ID 内容冲突会中止建库。

## 前瞻更新

首次可用和历史快照同一收盘日的行情，按 [模拟交易流程](trading.md#前瞻模拟交易) 生成首对决定。每个后续交易日收盘后，在下次开盘前更新行情和新闻。以下命令假设已有首份 `feed-000.csv` 及对应订单。

```bash
python -m rsi_arena.benchmarks.trading.data --previous "$work/feed-000.csv" \
  --output "$work/feed-001.csv"
python -m rsi_arena.benchmarks.trading.yahoo_news --revision latest \
  --output "$work/yahoo-001.jsonl"
rsi-arena-trading paper --run-root "$work/rolling/fold-003/run" \
  --csv "$work/feed-001.csv" --news "$work/yahoo-001.jsonl"
```

Kaggle 实验使用 `headlines --version latest` 的对应输出。新决策只接收上次收盘后至本次收盘期间新可见的文章。迟到的更正不会回填旧决定。新交易日可见集合保存在 `trading-paper/news-日期.json`，重跑会校验已保存的决定与可见集合。没有新增匹配新闻时，原有文章仍按窗口自然过期。这里的命令按次运行，没有定时任务或真实下单。
