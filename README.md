# 同花顺量化交易本地模拟系统 (THS Simulator)

本项目是一个基于 Python 的本地量化投资系统，旨在复刻同花顺 MindGo 量化平台的 API 接口，支持策略的**历史回测**与**模拟实盘**。项目采用模块化设计，集成了多种数据源（AkShare, Baostock, Tushare），并提供了直观的 Web 前端界面和交互式的命令行工具。

## 核心功能

*   **全功能回测引擎**: 基于 Backtrader 封装，支持日线级别的历史回测，提供详细的策略性能指标（夏普比率、最大回撤等）和收益曲线图。
*   **模拟实盘交易 (Live Trading)**: 
    *   提供 `MockEnv` 模拟环境，支持在本地持久化管理账户资产（JSON存储）。
    *   支持**交互式交易执行**：策略生成的订单在执行前可由用户手动确认或修改（价格/数量），模拟真实的交易决策过程。
    *   支持**时间旅行**：可通过 `--date` 参数模拟过去任意日期的交易状态，方便复盘验证。
*   **Web 可视化界面**: 基于 Streamlit 构建的 Web UI，支持图形化配置回测参数、运行策略并展示多维度报表。
*   **多源数据支持**: 自动管理本地数据缓存 (`data/ashare/`)，支持 AkShare (默认)、Baostock (推荐)、Tushare 等数据源，具备自动降级和异常重试机制。
*   **高度兼容**: API 设计尽可能贴近同花顺 MindGo 平台，支持 `init`, `handle_bar`, `run_query` 等标准接口，方便策略移植。

## 目录结构

```text
.
├── mindgo_api/         # API 核心实现与引擎封装
├── live_trading/       # 模拟实盘交易系统
│   ├── run_live.py     # 实盘模拟启动入口
│   ├── mock_env.py     # 模拟环境与交易撮合逻辑
│   ├── account_manager.py # 账户资产管理 (JSON持久化)
│   └── portfolios/     # 账户数据存储目录
├── web_ui/             # Web 前端界面源码
├── strategies/         # 策略脚本存放目录
├── data/               # 本地数据缓存
├── outputs/            # 回测结果输出（图表、CSV指标）
├── logs/               # 系统运行日志
├── run_backtest.py     # 历史回测启动入口
├── run_web.sh          # Web 界面启动脚本
└── requirements.txt    # 项目依赖配置
```

## 快速开始

### 1. 安装依赖

确保你的 Python 版本 >= 3.8。

```bash
pip install -r requirements.txt
```

### 2. 运行 Web 界面 (推荐)

最简单的方式是通过 Web 界面进行回测操作：

```bash
./run_web.sh
```

启动后浏览器将自动打开 `http://localhost:8501`。

### 3. 命令行回测 (Backtest)

如果你更喜欢命令行，可以使用 `run_backtest.py`：

```bash
# 运行示例策略，使用 Baostock 数据源
python3 run_backtest.py \
    --strategy strategies/sample_strategy.py \
    --start 2024-01-01 \
    --end 2024-03-01 \
    --symbols 600519.SH,000858.SZ \
    --cash 1000000 \
    --data-source baostock
```

### 4. 模拟实盘 (Live Trading)

模拟实盘模式允许你像在真实交易中一样每天运行策略。系统会记录你的持仓和资金变化。

**初始化账户并运行:**

```bash
# 创建/加载名为 'my_account' 的账户，初始资金 100万
# 指定当前模拟日期为 2026-03-02 (可选，默认是今天)
python3 live_trading/run_live.py \
    --account my_account \
    --strategy strategies/chanlun_guide_strategy.py \
    --cash 1000000 \
    --symbols 600036.SH,600000.SH \
    --date 2026-03-02
```

**交互式交易:**
运行过程中，当策略产生信号时，系统会进入交互模式：
```text
=== Recommended Actions ===
[1] BUY 600036.SH: 500 shares @ 38.66 Reason: ...
[2] BUY 600000.SH: 1000 shares @ 9.67 Reason: ...

Enter action numbers to execute (comma separated) or 'edit':
```
你可以输入 `1,2` 执行所有订单，或者输入 `edit` 手动修改成交价格和数量（模拟滑点或手动干预）。

**查看账户状态:**
账户文件保存在 `live_trading/portfolios/my_account.json`，包含详细的持仓成本、市值和盈亏信息。

## 数据源配置

项目支持多种数据源，可以通过命令行参数 `--data-source` 指定：

*   `auto`: 自动尝试（默认），顺序为 AkShare -> Baostock -> Tushare。
*   `baostock`: 推荐用于历史数据获取，速度较快且稳定。
*   `akshare`: 接口丰富，但在大量数据拉取时可能受限。
*   `tushare`: 需要 Token。请在环境变量中设置 `TUSHARE_TOKEN` 或在代码配置中填入。

## 策略开发指南

策略文件应放在 `strategies/` 目录下。支持的标准回调函数包括：

*   `init(context)`: 初始化逻辑，设置参数。
*   `handle_bar(context, bar_dict)`: 每日/每分钟调用一次，核心交易逻辑。
*   `before_trading(context)`: 开盘前调用。
*   `after_trading(context)`: 收盘后调用。

示例策略可参考 `strategies/sample_strategy.py` 和 `strategies/chanlun_guide_strategy.py`。

## 常见问题

1.  **数据拉取失败**: 请检查网络连接，或尝试更换数据源 (`--data-source baostock`)。非交易日拉取数据可能会返回空值，系统会自动处理部分缺失情况。
2.  **Baostock 登陆失败**: 偶尔会出现连接超时，通常重试即可。
3.  **回测与实盘差异**: 回测基于历史收盘价成交，实盘模拟基于策略运行时获取的实时/指定价格，且实盘包含手动确认环节。

## 许可证

MIT License
