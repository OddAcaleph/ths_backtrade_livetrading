from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt


@dataclass
class ReportResult:
    metrics: Dict[str, float]
    image_path: Path


def build_report(
    equity_curve: List[dict],
    output_dir: Path,
    benchmark_df: Optional[pd.DataFrame] = None,
    asset_df: Optional[pd.DataFrame] = None,
    multi_asset_df: Optional[Dict[str, pd.DataFrame]] = None,
    asset_name: str = "Asset Price",
    title: str = "Strategy vs Benchmark",
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> ReportResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # 过滤时间范围
    if start_date:
        start_dt = pd.to_datetime(start_date)
        equity_curve = [x for x in equity_curve if pd.to_datetime(x['date']) >= start_dt]
        if benchmark_df is not None and not benchmark_df.empty:
            benchmark_df = benchmark_df[benchmark_df['date'] >= start_dt]
        if asset_df is not None and not asset_df.empty:
            asset_df = asset_df[asset_df['date'] >= start_dt]
        if multi_asset_df:
            for key in multi_asset_df:
                if multi_asset_df[key] is not None and not multi_asset_df[key].empty:
                    multi_asset_df[key] = multi_asset_df[key][multi_asset_df[key]['date'] >= start_dt]
                    
    if end_date:
        end_dt = pd.to_datetime(end_date)
        equity_curve = [x for x in equity_curve if pd.to_datetime(x['date']) <= end_dt]
        if benchmark_df is not None and not benchmark_df.empty:
            benchmark_df = benchmark_df[benchmark_df['date'] <= end_dt]
        if asset_df is not None and not asset_df.empty:
            asset_df = asset_df[asset_df['date'] <= end_dt]
        if multi_asset_df:
            for key in multi_asset_df:
                if multi_asset_df[key] is not None and not multi_asset_df[key].empty:
                    multi_asset_df[key] = multi_asset_df[key][multi_asset_df[key]['date'] <= end_dt]

    df = pd.DataFrame(equity_curve)
    if df.empty:
        metrics = {
            "total_return": 0.0,
            "annual_return": 0.0,
            "benchmark_total_return": 0.0,
            "benchmark_annual_return": 0.0,
            "alpha": 0.0,
            "beta": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "information_ratio": 0.0,
            "max_drawdown": 0.0,
            "volatility": 0.0,
            "calmar": 0.0,
            "win_rate": 0.0,
            "avg_daily_return": 0.0,
        }
        return ReportResult(metrics=metrics, image_path=output_dir / "report.png")
    df = df.sort_values("date").reset_index(drop=True)
    df["return"] = df["value"].pct_change().fillna(0.0)
    df["cum"] = (1 + df["return"]).cumprod()
    df["rolling_max"] = df["cum"].cummax()
    df["drawdown"] = df["cum"] / df["rolling_max"] - 1.0
    total_return = df["cum"].iloc[-1] - 1.0
    days = max(len(df), 1)
    annual_return = (1 + total_return) ** (252 / days) - 1.0
    volatility = df["return"].std() * np.sqrt(252)
    sharpe = (df["return"].mean() * 252) / (volatility + 1e-9)
    max_drawdown = df["drawdown"].min()
    downside = df.loc[df["return"] < 0, "return"]
    downside_std = downside.std() * np.sqrt(252) if not downside.empty else 0.0
    sortino = (df["return"].mean() * 252) / (downside_std + 1e-9)
    win_rate = (df["return"] > 0).mean()
    avg_daily_return = df["return"].mean()
    benchmark_total_return = 0.0
    benchmark_annual_return = 0.0
    alpha = 0.0
    beta = 0.0
    information_ratio = 0.0
    benchmark_cum = None
    if benchmark_df is not None and not benchmark_df.empty:
        bench = benchmark_df.copy()
        bench = bench.sort_values("date").reset_index(drop=True)
        merged = pd.merge(df[["date", "return", "cum"]], bench, on="date", how="left")
        merged = merged.dropna(subset=["close"]).reset_index(drop=True)
        if not merged.empty:
            bench_return = merged["close"].pct_change()
            
            # Use First Open as the base if available to capture the first day's move
            # This aligns with standard practice (e.g. THS) where return includes the first day's change from Open/PrevClose
            if "open" in merged.columns and pd.notna(merged.iloc[0]["open"]):
                start_price = merged.iloc[0]["open"]
                if start_price != 0:
                    first_ret = (merged.iloc[0]["close"] - start_price) / start_price
                    bench_return.iloc[0] = first_ret
            
            bench_return = bench_return.fillna(0.0)
            bench_cum = (1 + bench_return).cumprod()
            benchmark_total_return = bench_cum.iloc[-1] - 1.0
            benchmark_annual_return = (1 + benchmark_total_return) ** (252 / len(merged)) - 1.0
            cov = np.cov(merged["return"], bench_return, ddof=0)[0][1]
            var = np.var(bench_return)
            beta = cov / (var + 1e-9)
            alpha = merged["return"].mean() * 252 - beta * (bench_return.mean() * 252)
            active = merged["return"] - bench_return
            information_ratio = (active.mean() * 252) / (active.std() * np.sqrt(252) + 1e-9)
            benchmark_cum = pd.DataFrame({"date": merged["date"], "cum": bench_cum})
    calmar = annual_return / (abs(max_drawdown) + 1e-9)
    metrics = {
        "total_return": float(total_return),
        "annual_return": float(annual_return),
        "benchmark_total_return": float(benchmark_total_return),
        "benchmark_annual_return": float(benchmark_annual_return),
        "alpha": float(alpha),
        "beta": float(beta),
        "sharpe": float(sharpe),
        "sortino": float(sortino),
        "information_ratio": float(information_ratio),
        "max_drawdown": float(max_drawdown),
        "volatility": float(volatility),
        "calmar": float(calmar),
        "win_rate": float(win_rate),
        "avg_daily_return": float(avg_daily_return),
    }
    image_path = output_dir / "report.png"
    fig, axes = plt.subplots(3, 1, figsize=(11, 10), sharex=True)
    axes[0].plot(df["date"], df["cum"], label="Strategy")
    if benchmark_cum is not None:
        axes[0].plot(benchmark_cum["date"], benchmark_cum["cum"], label="Benchmark")
    axes[0].set_title(title)
    axes[0].legend()
    axes[0].grid(axis='y', linestyle='--', alpha=0.5)
    
    # 绘制多标的价格曲线
    if multi_asset_df:
        # 使用归一化价格 (Normalized Price) 以便在同一坐标系下比较
        for symbol, df_asset in multi_asset_df.items():
            if df_asset.empty: continue
            asset = df_asset.copy().sort_values("date").reset_index(drop=True)
            # 归一化: 以第一天价格为基准 (1.0)
            first_price = asset["close"].iloc[0]
            if first_price > 0:
                asset["norm_close"] = asset["close"] / first_price
                axes[1].plot(asset["date"], asset["norm_close"], label=symbol)
        
        axes[1].set_title(f"Normalized Price: {asset_name}")
        axes[1].legend(fontsize='small', loc='upper left')
        axes[1].grid(axis='y', linestyle='--', alpha=0.5)
        
    elif asset_df is not None and not asset_df.empty:
        asset = asset_df.copy().sort_values("date").reset_index(drop=True)
        axes[1].plot(asset["date"], asset["close"], label=asset_name)
        axes[1].set_title(f"Price: {asset_name}")
        axes[1].legend()
        
    axes[2].fill_between(df["date"], df["drawdown"], color="red", alpha=0.3)
    axes[2].set_title("Drawdown")
    min_drawdown = float(df["drawdown"].min())
    y_min = min_drawdown * 1.1 if min_drawdown < 0 else -0.001
    axes[2].set_ylim(y_min, 0.0)
    fig.tight_layout()
    fig.savefig(image_path, dpi=150)
    plt.close(fig)
    return ReportResult(metrics=metrics, image_path=image_path)
