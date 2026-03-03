from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path

import pandas as pd

from mindgo_api import set_engine, setup_logger, log
from mindgo_api.engine import BacktestEngine, EngineConfig
from mindgo_api.report import build_report


def load_strategy(path: Path):
    spec = importlib.util.spec_from_file_location("strategy_module", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    functions = {}
    for name in [
        "init",
        "handle_bar",
        "before_trading",
        "after_trading",
        "open_auction",
        "on_order",
        "on_trade",
        "handle_tick",
    ]:
        if hasattr(module, name):
            functions[name] = getattr(module, name)
    return functions, module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--strategy", required=True)
    parser.add_argument("--start", required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--cash", type=float, default=1_000_000)
    parser.add_argument("--symbols", default="")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--log-dir", default="logs")
    parser.add_argument("--output-dir", default="outputs")
    parser.add_argument("--refresh-data", action="store_true")
    parser.add_argument("--data-source", default="akshare")
    parser.add_argument("--tushare-token", default="")
    args = parser.parse_args()

    config = EngineConfig(
        start=args.start,
        end=args.end,
        cash=args.cash,
        data_dir=Path(args.data_dir),
        log_dir=Path(args.log_dir),
        output_dir=Path(args.output_dir),
        refresh_data=args.refresh_data,
        data_source=args.data_source,
        tushare_token=args.tushare_token or None,
    )
    setup_logger(config.log_dir)
    engine = BacktestEngine(config)
    set_engine(engine)
    functions, module = load_strategy(Path(args.strategy))
    engine.set_strategy_functions(functions)
    symbols = [s for s in args.symbols.split(",") if s]
    if symbols:
        engine.subscribe(symbols)
    engine.pre_init()
    if not engine.context.universe:
        fallback = list(getattr(module, "DEFAULT_SYMBOLS", []))
        if not fallback:
            fallback = list(getattr(module, "UNIVERSE", []))
        if not fallback:
            fallback = list(getattr(module, "symbols", []))
        if fallback:
            engine.subscribe(fallback)
    result = engine.run()
    subscribed = engine.context.universe
    benchmark_symbol = engine.context.benchmark or "000300.SH"
    asset_symbol = subscribed[0] if subscribed else benchmark_symbol
    benchmark_df = engine.data_provider.get_ashare_history(
        benchmark_symbol, config.start, config.end, refresh=False
    )
    
    # 获取所有订阅股票的数据，用于绘图
    multi_asset_df = {}
    if subscribed:
        for sym in subscribed:
            df = engine.data_provider.get_ashare_history(
                sym, config.start, config.end, refresh=False
            )
            if df is not None and not df.empty:
                multi_asset_df[sym] = df
    else:
        # 如果没有订阅，使用基准或单一资产
        asset_df = engine.data_provider.get_ashare_history(
            asset_symbol, config.start, config.end, refresh=False
        )
        if asset_df is not None:
            multi_asset_df[asset_symbol] = asset_df

    report = build_report(
        result["equity_curve"],
        config.output_dir,
        benchmark_df=benchmark_df,
        multi_asset_df=multi_asset_df, # 传入字典
        asset_name="Multi Assets" if len(multi_asset_df) > 1 else asset_symbol,
        title=f"{args.strategy} vs {benchmark_symbol}",
        start_date=config.start,
        end_date=config.end,
    )
    
    # Save equity curve to CSV for interactive plotting in Web UI
    # Re-process the equity curve dataframe similar to build_report logic
    equity_df = pd.DataFrame(result["equity_curve"])
    if not equity_df.empty:
        equity_df = equity_df.sort_values("date").reset_index(drop=True)
        equity_df["return"] = equity_df["value"].pct_change().fillna(0.0)
        equity_df["cum"] = (1 + equity_df["return"]).cumprod()
        
        # Calculate Benchmark Curve
        if benchmark_df is not None and not benchmark_df.empty:
             bench = benchmark_df.copy().sort_values("date").reset_index(drop=True)
             # Align dates
             merged = pd.merge(equity_df[["date", "cum"]], bench[["date", "close", "open"]], on="date", how="left")
             
             # Calculate benchmark return similar to build_report
             bench_ret = merged["close"].pct_change()
             if "open" in merged.columns and pd.notna(merged.iloc[0]["open"]):
                 start_p = merged.iloc[0]["open"]
                 if start_p != 0:
                     bench_ret.iloc[0] = (merged.iloc[0]["close"] - start_p) / start_p
             
             bench_ret = bench_ret.fillna(0.0)
             merged["benchmark_cum"] = (1 + bench_ret).cumprod()
             
             # Merge back to equity_df for export
             equity_df = pd.merge(equity_df, merged[["date", "benchmark_cum"]], on="date", how="left")
        
        equity_path = config.output_dir / "equity.csv"
        equity_df.to_csv(equity_path, index=False)
        log.info(f"资金曲线数据已保存: {equity_path}")
    
    metrics_df = pd.DataFrame([report.metrics])
    metrics_path = config.output_dir / "metrics.csv"
    metrics_df.to_csv(metrics_path, index=False)
    metric_names = {
        "total_return": "策略总收益率",
        "annual_return": "策略年化收益率",
        "benchmark_total_return": "基准总收益率",
        "benchmark_annual_return": "基准年化收益率",
        "alpha": "Alpha",
        "beta": "Beta",
        "sharpe": "夏普比率",
        "sortino": "索提诺比率",
        "information_ratio": "信息比率",
        "max_drawdown": "最大回撤",
        "volatility": "年化波动率",
        "calmar": "卡玛比率",
        "win_rate": "胜率",
        "avg_daily_return": "平均日收益率",
    }
    for key, value in report.metrics.items():
        label = metric_names.get(key, key)
        log.info(f"{label}: {value:.6f}")
    subscribed = engine.context.universe
    if subscribed:
        positions = result["context"].portfolio.positions
        summary_rows = []
        for sym in subscribed:
            sym_orders = [
                o
                for o in result["orders"]
                if o.order_book_id == sym and o.status in {"completed", "partial"}
            ]
            buy_amount = 0
            sell_amount = 0
            buy_cash = 0.0
            sell_cash = 0.0
            for o in sym_orders:
                qty = int(abs(o.filled)) if o.filled else int(abs(o.amount))
                cash = float(o.price) * qty
                if o.side == "buy":
                    buy_amount += qty
                    buy_cash += cash
                else:
                    sell_amount += qty
                    sell_cash += cash
            pos = positions.get(sym)
            end_qty = int(pos.quantity) if pos else 0
            end_value = float(pos.market_value) if pos else 0.0
            gross_pnl = sell_cash - buy_cash + end_value
            summary_rows.append(
                {
                    "symbol": sym,
                    "orders": len(sym_orders),
                    "buy_amount": buy_amount,
                    "sell_amount": sell_amount,
                    "buy_cash": buy_cash,
                    "sell_cash": sell_cash,
                    "end_quantity": end_qty,
                    "end_market_value": end_value,
                    "gross_pnl": gross_pnl,
                }
            )
        summary_df = pd.DataFrame(summary_rows).sort_values(
            by=["gross_pnl", "symbol"], ascending=[False, True]
        )
        summary_path = config.output_dir / "symbol_summary.csv"
        summary_df.to_csv(summary_path, index=False)
        log.info("分标的汇总(数量/金额为粗略估算，未扣手续费):")
        for row in summary_rows:
            log.info(
                f"{row['symbol']} | 订单数={row['orders']} | 买入股数={row['buy_amount']} | 卖出股数={row['sell_amount']} | "
                f"期末持仓={row['end_quantity']} | 期末市值={row['end_market_value']:.2f} | 粗略盈亏={row['gross_pnl']:.2f}"
            )
        log.info(f"分标的汇总文件: {summary_path}")
    log.info(f"回测完成，结果图片: {report.image_path}")
    log.info(f"指标文件: {metrics_path}")


if __name__ == "__main__":
    main()
