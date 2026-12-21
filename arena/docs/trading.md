# Trading benchmark

这里的预测是一个可结算的持仓决定。每个美股交易日收盘后，策略读取最近若干天的开高低收、成交量和自己的账户，给出下个交易日开盘时的目标仓位。评测器保管后续价格、负责撮合和计分。全程使用模拟账户，没有券商接口。

默认仅提供行情。使用 `prepare --news` 可启用 [Trading-News 的历史新闻检索、数据下载与前瞻更新](trading-news.md)，沿用下文的时间划分、选版规则与计分方式。

## 复跑历史实验

在仓库根目录执行。需要 Linux、Python 3.11+、Git 和可创建命名空间的 `bwrap`。默认示例只做离线策略搜索，下载数据后无需模型、Docker 或外部网络。每次使用新的输出目录，保留之前的行情和运行记录。

```bash
# 已有 .venv 时可以跳过创建
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e './arena[trading]'
source .venv/bin/activate

mkdir -p .local
work=$(mktemp -d "$PWD/.local/trading-XXXXXX")
python -m rsi_arena.benchmarks.trading.data --version 265 \
  --start 2020-01-01 --end 2026-12-18 --output "$work/us.csv"

rsi-arena-trading prepare --csv "$work/us.csv" --output "$work/history" \
  --windows 6 2 4 --lookback 20 --horizon 20 --folds 3 --check-calendar

for fold in "$work"/history/fold-*; do
  rsi-arena launch --experiment-toml "$fold/experiment.toml" \
    --workspace-root arena/examples/trading --run-root "$fold/run" || break
  rsi-arena-trading select --run-root "$fold/run" || break
  rsi-arena-trading test --run-root "$fold/run" || break
done
rsi-arena-trading report --run-root "$work"/history/fold-*/run > "$work/comparison.md"
```

只跑一轮时省略 `--folds 3`，直接用 `fold="$work/history"` 执行循环体。输出目录含完整行情、实验配置和运行记录，只供控制器访问。候选工作区只传入 [种子目录](../examples/trading/)，不要把整个仓库或数据目录作为工作区。

### 每轮如何选版

借鉴 [FinRL 的分期评估流程](https://finrl.readthedocs.io/en/latest/start/three_layer/environments.html)。`--windows 6 2 4` 分别指定三个阶段的窗口数，每个窗口从现金重新开始。最近一轮按下表划分，日期从首次成交到末次收盘。

| 阶段 | 交易日期 | 用途 |
| --- | --- | --- |
| A 开发 | 2026-01-07 至 06-30 | 6 个 20 日窗口。允许查看轨迹和分数、修改代码、重复运行，Arena 保存候选快照 |
| B 验证 | 2026-07-01 至 08-26 | 2 个窗口。开发结束后，控制器对 H₀ 和合格快照去重并比较窗口均分，平分优先 H₀，然后按快照顺序 |
| C 盲测 | 2026-08-27 至 12-18 | 4 个窗口。只评测 H₀ 与 B 的入选快照，逐窗配对。若 H₀ 胜出则共用一次执行 |

每轮从同一个 H₀ 独立启动。第一轮、第二轮的盲测分别覆盖 2026-01-07 至 05-01 和 05-04 至 08-26。每轮向后移动整个 C 段，已经过去的交易日可以进入下一轮 A 或 B。三轮 C 互不重叠。每次决策的回看期可以覆盖前一段已经公布的价格，不能看到当次成交价和后续价格。

`prepare` 从 CSV 尾部向前排窗口。最少交易日数为 `lookback + (A + B + folds × C) × horizon`。例如三轮用 420 个交易日，其余早期价格保留在数据快照里。启用 `--check-calendar` 可检查整个输入是否逐日覆盖 XNYS 交易日。

[离线优化器](../examples/trading/learn.py) 先比较每日等权、按最近 5 个收盘价选强势半组、选弱势半组，再用 15 个收盘价试验表现较好的方向。它用 A 上均分最高的版本完成开发。B 的评测对象包含开发中保留的其他快照，因此最终入选版本可能不同。该示例演示参数搜索。使用模型修改 Pi 代码与技能的方式见下文。

### 决策、撮合和计分

[策略入口](../examples/trading/strategy.py) 为 `decide(observation)`。输入有 `as_of`、`symbols`、`history`、`account` 和 `rules`。账户含现金、权益、持仓股数和上日成交。Python 策略每天启动一个隔离进程，只装入标准库与 `strategy.py`。Pi 每天也用独立的会话。以下决定保留 50% 现金，其余两个标的各占 25%。

```json
{"target_weights":{"AAPL":0.25,"MSFT":0.25},"cash_weight":0.5,"reason":"控制集中度"}
```

- 股票与现金的单项权重必须在 [0, 1] 内，未提及的标的按零处理。含现金的合计在 [0.999, 1.001] 内时，全部权重按原比例除以合计值。例如，合计为 0.9999 时，每项都除以 0.9999。理由需有 1 到 2000 个字符。
- 历史评测中，超出容差、未知标的、空指令或其他不合规决定只跳过当日调仓。沿用原股数和现金，不产生交易成本，仍按当日收盘计值。首日跳过就保留现金。下一日照常决策，整窗按实际净值计分。宿主资源故障仍中断评测，待恢复后续跑。
- 账本记录有效订单的原始权重合计 `submitted_weight_sum`、归一化标记 `normalized` 和实际订单 `decision`。跳过时 `decision` 为空，原因在 `skip_reason`。窗口指标 `normalized_decisions` 和 `skipped_decisions` 分别统计两类情况。
- 每窗初始资金 100,000，允许碎股，现金无息。以次日开盘价按扣费后的权益调仓。按买卖双向成交金额分别收取 1 个基点手续费和 5 个基点滑点。可用 `--initial-cash`、`--fee-bps`、`--slippage-bps` 覆盖。每日收盘盯市，最后一日不强制卖出。
- H₀ 是初始策略，本示例每日调回等权。评分基准是等权买入后持有，仅在首次开盘建仓，采用相同费用。设 x 为本窗净收益率减去基准收益率，单位为百分点。有效得分为 `0.5 + atan(x) / π`，在跑平基准时为 0.5。分数变化和收益变化的单位不同。
- `run/trading-validation/winner.json` 保存 B 上的各版本分数与入选树。通用盲评入口也检查入选树。`run/held-out-evaluation/roster-report.json` 给出 C 的覆盖率和配对得分。`run/trading-comparison.json` 提供各窗口的净收益、基准收益、回撤、换手、成交成本和相对 H₀ 的收益差。报告取各窗口算术平均，不拼接复利曲线。
- `select` 和 `test` 重复执行会复用已完成记录。不可中途修改冻结行情、实验配置、评测实现或 Pi 运行配置。若开发运行中断，通用示例使用 `rsi-arena launch --resume --run-root "$fold/run"`。Pi 使用 [Codex 恢复命令](open-learning-codex.md)。

## 前瞻模拟交易

最新一轮选好版本后，用同一个 `run` 启动连续的模拟账户。初始账户与历史盲测分开。运行者需要在每个交易日美东时间 17:00 之后、下次开盘之前执行。先取数据，再调用 `paper`。交易日和开收盘边界由 [exchange_calendars](https://github.com/gerrymanoim/exchange_calendars) 的 XNYS 日历提供，含夏令时和提前收盘，参考 [NYSE 日历](https://www.nyse.com/trade/hours-calendars)。

```bash
run="$work/history/fold-003/run"
# 第一次。起始日期要提供至少 lookback 个完整交易日
python -m rsi_arena.benchmarks.trading.data --yahoo --start 2026-09-01 \
  --output "$work/feed-000.csv"
rsi-arena-trading paper --run-root "$run" --csv "$work/feed-000.csv"

# 下一个交易日收盘并发布数据后执行。此后依次使用 001 → 002 等新文件名
python -m rsi_arena.benchmarks.trading.data --previous "$work/feed-000.csv" \
  --output "$work/feed-001.csv"
rsi-arena-trading paper --run-root "$run" --csv "$work/feed-001.csv"
```

首次数据需与历史实验的标的完全一致，最新交易日不得早于该轮 C 段末日。首次执行会从归档中恢复 H₀ 与 B 选定的策略，并写入同一交易日的两份决定。下一份日线到达后，先按已保存的决定结算，再发出新决定，直至达到一窗的 `horizon`。本 CLI 每次只推进现有行情，不会常驻调度。

- `run/trading-paper/orders-日期.json` 记录观察日、实际写入时间、目标交易日、行情摘要和各策略决定。相同数据重复执行只读取原决定。
- `settled-日期.json` 保存当天成交和权益，`summary.json` 的 `waiting_for_close` 表示尚待日线，`complete` 表示完成。若错过下一次开盘，不能补写订单。已启动的序列会在需要补单时停在 `missed_decision`。
- 新 CSV 必须保留原始前缀。行情被修订、缺日、倒退或更改标的时停止，保留原始文件供检查。以主机 UTC 时钟和本地只写一次的收据为准。公开竞赛应另行保存带第三方时间戳的承诺，避免依赖控制器自证。

## 数据与局限

| 来源 | 适用场景 | 已验证的样本 |
| --- | --- | --- |
| [Kaggle S&P 500 Stocks](https://www.kaggle.com/datasets/darkmatternet/s-and-p-500-stocks-25-years-of-data-updated-daily) | 固定历史版，下载时校验 v265 压缩包摘要，排除归档生成日 | 2020-01-02 至 2026-12-18，1,751 个交易日，17,510 行 |
| Yahoo Finance chart | 前瞻日线，直接读取 quote OHLC，接口可能限流、延迟或修订。限个人研究，使用前核对数据授权，可参考 [yfinance 的说明](https://github.com/ranaroussi/yfinance) | 同一组股票，2026-09-01 至 12-18 共 77 日，已测试增量更新 |
| [AI-Trader v1](https://github.com/HKUDS/AI-Trader/tree/Official-AITrader-v1/data) | 可选本地导入，合并每天美东 10 至 15 点的六个小时标签，仅作日线代理 | AAPL、AMZN、MSFT 共 29 日，适合接口测试，不用于前瞻撮合 |

示例固定股票池为 AAPL、AMZN、CAT、DIS、JNJ、JPM、KO、MSFT、PG、XOM。用 `--symbols` 可指定其他完整覆盖的股票。上面 v265 十股 CSV 的 SHA-256 为 `22c4f60027a11e9cb9b751ffbd680b93ab2fd692a8f6427bbbb91a4746a8d249`。每份下载生成同名 `.csv.json`，含源地址或源文件摘要、时间范围和价格口径。行情、缓存、运行记录均放在本地忽略目录。

```bash
python -m rsi_arena.benchmarks.trading.data --ai-trader-dir "$AI_TRADER_V1/data" \
  --symbols AAPL AMZN MSFT --output "$work/ai-trader.csv"
rsi-arena-trading prepare --csv "$work/ai-trader.csv" --output "$work/short" \
  --windows 2 1 1 --lookback 5 --horizon 5
```

自备历史数据需按日期升序提供 `date,symbol,open,high,low,close,volume`，每个交易日每只股票恰好一行。数据准备脚本不会用未来报价填空。美股正式回测建议开启交易日检查。

当前股票池有幸存者偏差，无法证明每条历史报价在当时已按此版本发布。成交按数据商提供的价格计算，没有另行处理公司行动、股息再投资、借贷、流动性限制或市场冲击。不同数据商的价格口径可能不同。历史日期的隔离也无法排除模型预训练记忆。评估真正的未来表现应使用冻结策略与前瞻记录。收益只用于检验模拟流程。

## 用 Codex Judge 演化 Pi

使用已登录的 Codex CLI 时，可省略两个 Judge 参数，在生成的 TOML 的 `[baseline.config]` 中设置 `auth_file = "~/.codex/auth.json"`。Codex Judge 在独立 Pi 工作区读取开发反馈，自主编辑文件，执行复测并用 `rsi-arena finish` 提名。Arena 冻结候选，Trading 的 `select` 和 `test` 分别负责私有验证与留出评测。下方示例适用于自备 Responses API 的 Judge。

按 [Open Learning](open-learning-codex.md) 说明配置 Codex CLI，按 [Pi 准备步骤](polymarket-news.md#prepare-pi) 准备 Docker、Pi Git 种子和对应的离线 npm 缓存。创建控制器私有的 `$work/pi.json`，替换以下占位值。用 `docker image inspect IMAGE --format '{{.Id}}'` 获取本机不可变镜像 ID。配置只写环境变量名，密钥留在宿主机。

```json
{
  "solver_image": "sha256:<64位十六进制镜像ID>",
  "npm_cache": "/absolute/path/to/npm-cache",
  "provider": "trading-solver",
  "model": {"id": "solver-model-id", "name": "Trading solver"},
  "base_url": "https://solver.example/v1",
  "credential_env": "PI_API_KEY",
  "timeout_sec": 300,
  "reasoning_effort": "low"
}
```

Pi 通过宿主模型代理访问 Chat Completions，决策容器使用 `--network=none`。指定以下两个 Judge 参数时，生成的 TOML 会为 Codex 启用 `sandbox_network="open"` 并只传递指定的 Judge 密钥映射。该选项允许优化器访问外网。正式评测应在运行环境限制其网络出口到模型服务，防止查询外部行情。Open Learning 的预算目标仅用于观测，模型调用可能产生费用，建议先设置提供商限额。

```bash
# 宿主机事先设置 PI_API_KEY、JUDGE_API_KEY、PI_SEED、JUDGE_MODEL、JUDGE_BASE_URL
# JUDGE_BASE_URL 应指向支持 Responses API 的服务根路径，例如 https://judge.example/v1
rsi-arena-trading prepare --csv "$work/us.csv" --output "$work/pi" \
  --windows 1 1 1 --lookback 20 --horizon 2 --check-calendar \
  --pi-runtime "$work/pi.json" --judge-model "$JUDGE_MODEL" --judge-base-url "$JUDGE_BASE_URL"
rsi-arena baseline launch --baseline codex --experiment-toml "$work/pi/experiment.toml" \
  --workspace-root "$PI_SEED" --run-root "$work/pi/run"
rsi-arena-trading select --run-root "$work/pi/run"
rsi-arena-trading test --run-root "$work/pi/run"
```

这里的 2 日窗口供低成本联调。Judge 查看 A 的任务材料与反馈、改动可复用的 Pi 代码或技能，再调用 `rsi-arena finish`。控制器按相同的 B、C 规则比较快照。Pi 每个评测窗口构建一次，每个交易日启动独立会话，从 `/observation.json` 读取输入，在 `/app/decision.json` 写入决定。使用预先准备好的运行环境时，可设置 `TRADING_PI_SMOKE_ROOT` 指向同时包含 `seed/` 和 `npm-cache/` 的目录，并设置 `TRADING_PI_SMOKE_IMAGE` 为镜像 ID，执行 `python -m pytest -q arena/tests/test_trading*.py`。该测试使用本地模拟模型。
