from __future__ import annotations

import argparse
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Set

import pandas as pd

from mindgo_api.data import DataConfig, DataProvider


def _baostock_symbols(day: str) -> List[str]:
    import baostock as bs

    login_result = bs.login()
    if login_result.error_code != "0":
        raise RuntimeError(
            f"baostock login failed: {login_result.error_code} {login_result.error_msg}"
        )
    rs = bs.query_all_stock(day=day)
    if rs.error_code != "0":
        raise RuntimeError(f"baostock query failed: {rs.error_code} {rs.error_msg}")
    symbols = []
    while rs.next():
        code = rs.get_row_data()[0]
        if "." in code:
            market, num = code.split(".", 1)
            suffix = "SH" if market.lower() == "sh" else "SZ"
            symbols.append(f"{num}.{suffix}")
    bs.logout()
    return symbols


def _baostock_symbol_set(day: str) -> Set[str]:
    return set(_baostock_symbols(day))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--data-source", default="baostock")
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--retry-count", type=int, default=3)
    parser.add_argument("--retry-backoff", type=float, default=1.0)
    parser.add_argument("--tushare-token", default="")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    logger = logging.getLogger("sync")

    if args.symbols:
        symbols = [s for s in args.symbols.split(",") if s]
    else:
        if args.data_source != "baostock":
            raise RuntimeError("symbols required when data-source is not baostock")
        day = args.end or datetime.now().strftime("%Y-%m-%d")
        try:
            symbols = _baostock_symbols(day)
        except Exception as exc:
            raise RuntimeError(f"baostock标的列表获取失败: {exc}") from exc

    valid_set = None
    if args.data_source == "baostock":
        day = args.end or datetime.now().strftime("%Y-%m-%d")
        try:
            valid_set = _baostock_symbol_set(day)
        except Exception as exc:
            logger.warning(f"baostock标的列表获取失败: {exc}")
            valid_set = None
        if valid_set is not None:
            for sym in symbols:
                if sym not in valid_set:
                    logger.warning(f"baostock无该标的: {sym}")

    config = DataConfig(
        data_dir=Path(args.data_dir),
        data_source=args.data_source,
        retry_count=args.retry_count,
        retry_backoff=args.retry_backoff,
        tushare_token=args.tushare_token or None,
    )
    provider = DataProvider(config)

    start = args.start
    end = args.end
    total = len(symbols)
    for idx, symbol in enumerate(symbols, 1):
        logger.info(f"[{idx}/{total}] {symbol}")
        provider.get_ashare_history(symbol, start=start, end=end, refresh=args.refresh)
        cached = provider.load_cached(symbol)
        if cached is None or cached.empty:
            logger.warning(f"未落盘: {symbol}")


if __name__ == "__main__":
    main()
