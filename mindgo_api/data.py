from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

import logging
import pandas as pd
import time
import os


@dataclass
class DataConfig:
    data_dir: Path
    data_source: str = "akshare"
    retry_count: int = 3
    retry_backoff: float = 1.0
    tushare_token: Optional[str] = None


class DataProvider:
    def __init__(self, config: DataConfig):
        self.config = config
        self.ashare_dir = self.config.data_dir / "ashare"
        self.ashare_dir.mkdir(parents=True, exist_ok=True)
        self._failed_symbols = set()
        self._bs_logged_in = False
        self._bs = None

    def _fetch_history(
        self,
        symbol: str,
        start: Optional[str],
        end: Optional[str],
        adjust: str,
    ) -> Optional[pd.DataFrame]:
        if self.config.data_source == "auto":
            return self._fetch_history_auto(symbol, start, end, adjust)
        if self.config.data_source == "baostock":
            return self._fetch_history_baostock(symbol, start, end, adjust)
        if self.config.data_source == "tushare":
            return self._fetch_history_tushare(symbol, start, end, adjust)
        return self._fetch_history_akshare(symbol, start, end, adjust)

    def _fetch_history_auto(
        self,
        symbol: str,
        start: Optional[str],
        end: Optional[str],
        adjust: str,
    ) -> Optional[pd.DataFrame]:
        logger = logging.getLogger("mindgo")
        last_error = None
        try:
            df = self._fetch_history_akshare(symbol, start, end, adjust)
            if df is not None and not df.empty:
                return df
        except Exception as exc:
            last_error = exc
            logger.warning(f"akshare拉取失败，尝试备用源: {symbol} error={exc}")
        try:
            df = self._fetch_history_baostock(symbol, start, end, adjust)
            return df
        except Exception as exc:
            last_error = exc
            logger.warning(f"baostock拉取失败: {symbol} error={exc}")
        try:
            df = self._fetch_history_tushare(symbol, start, end, adjust)
            return df
        except Exception as exc:
            last_error = exc
            logger.warning(f"tushare拉取失败: {symbol} error={exc}")
        if last_error is not None:
            raise last_error
        return pd.DataFrame()

    def _fetch_history_akshare(
        self,
        symbol: str,
        start: Optional[str],
        end: Optional[str],
        adjust: str,
    ) -> Optional[pd.DataFrame]:
        import akshare as ak

        logger = logging.getLogger("mindgo")
        symbol_code = symbol.replace(".SZ", "").replace(".SH", "")
        attempts = max(self.config.retry_count, 1)
        for attempt in range(1, attempts + 1):
            try:
                df = ak.stock_zh_a_hist(
                    symbol=symbol_code,
                    start_date=start or "19900101",
                    end_date=end or datetime.now().strftime("%Y%m%d"),
                    adjust=adjust,
                )
                if df is None or df.empty:
                    df = ak.index_zh_a_hist(
                        symbol=symbol_code,
                        start_date=start or "19900101",
                        end_date=end or datetime.now().strftime("%Y%m%d"),
                    )
                return df
            except Exception as exc:
                if attempt >= attempts:
                    raise
                logger.warning(
                    f"数据源请求失败，准备重试: {symbol} attempt={attempt}/{attempts} error={exc}"
                )
                time.sleep(self.config.retry_backoff * attempt)
        return pd.DataFrame()

    def _fetch_history_baostock(
        self,
        symbol: str,
        start: Optional[str],
        end: Optional[str],
        adjust: str,
    ) -> Optional[pd.DataFrame]:
        logger = logging.getLogger("mindgo")
        attempts = max(self.config.retry_count, 1)
        for attempt in range(1, attempts + 1):
            try:
                bs = self._ensure_bs_login()
                start_date = self._format_bs_date(start) or "1990-01-01"
                end_date = self._format_bs_date(end) or datetime.now().strftime("%Y-%m-%d")
                fields = "date,open,high,low,close,volume,amount"
                adjustflag = "1" if adjust == "hfq" else "3" if adjust == "qfq" else "2"
                code = self._baostock_code(symbol)
                rs = bs.query_history_k_data_plus(
                    code,
                    fields,
                    start_date=start_date,
                    end_date=end_date,
                    frequency="d",
                    adjustflag=adjustflag,
                )
                if rs.error_code != "0":
                    raise RuntimeError(
                        f"baostock query failed: {rs.error_code} {rs.error_msg}"
                    )
                data_list = []
                while rs.next():
                    data_list.append(rs.get_row_data())
                if not data_list:
                    return pd.DataFrame()
                df = pd.DataFrame(data_list, columns=rs.fields)
                return df
            except Exception as exc:
                if attempt >= attempts:
                    raise
                logger.warning(
                    f"数据源请求失败，准备重试: {symbol} attempt={attempt}/{attempts} error={exc}"
                )
                time.sleep(self.config.retry_backoff * attempt)
        return pd.DataFrame()

    def _fetch_history_tushare(
        self,
        symbol: str,
        start: Optional[str],
        end: Optional[str],
        adjust: str,
    ) -> Optional[pd.DataFrame]:
        import tushare as ts

        token = self.config.tushare_token or os.environ.get("TUSHARE_TOKEN")
        if not token:
            raise RuntimeError("tushare token missing")
        logger = logging.getLogger("mindgo")
        attempts = max(self.config.retry_count, 1)
        for attempt in range(1, attempts + 1):
            try:
                pro = ts.pro_api(token)
                start_date = pd.to_datetime(start).strftime("%Y%m%d") if start else None
                end_date = pd.to_datetime(end).strftime("%Y%m%d") if end else None
                df = pro.daily(
                    ts_code=symbol,
                    start_date=start_date,
                    end_date=end_date,
                )
                if df is None or df.empty:
                    df = pro.index_daily(
                        ts_code=symbol,
                        start_date=start_date,
                        end_date=end_date,
                    )
                if df is None or df.empty:
                    return pd.DataFrame()
                df = df.rename(
                    columns={
                        "trade_date": "date",
                        "vol": "volume",
                        "amount": "amount",
                    }
                )
                df = df[["date", "open", "high", "low", "close", "volume", "amount"]]
                return df
            except Exception as exc:
                if attempt >= attempts:
                    raise
                logger.warning(
                    f"数据源请求失败，准备重试: {symbol} attempt={attempt}/{attempts} error={exc}"
                )
                time.sleep(self.config.retry_backoff * attempt)
        return pd.DataFrame()

    def _ensure_bs_login(self):
        if self._bs_logged_in and self._bs is not None:
            return self._bs
        try:
            import baostock as bs
        except Exception as exc:
            raise RuntimeError("baostock not installed") from exc
        login_result = bs.login()
        if login_result.error_code != "0":
            raise RuntimeError(
                f"baostock login failed: {login_result.error_code} {login_result.error_msg}"
            )
        self._bs_logged_in = True
        self._bs = bs
        return bs

    def _baostock_code(self, symbol: str) -> str:
        if "." in symbol:
            code, suffix = symbol.split(".", 1)
            prefix = "sh" if suffix.upper() == "SH" else "sz"
            return f"{prefix}.{code}"
        if symbol.startswith("6"):
            return f"sh.{symbol}"
        if symbol.startswith("0") or symbol.startswith("3"):
            return f"sz.{symbol}"
        return f"sz.{symbol}"

    def _format_bs_date(self, date_str: Optional[str]) -> Optional[str]:
        if not date_str:
            return None
        dt = pd.to_datetime(date_str)
        return dt.strftime("%Y-%m-%d")

    def _normalize_history_df(self, df: pd.DataFrame) -> pd.DataFrame:
        if df is None or df.empty:
            return pd.DataFrame()
        if "日期" in df.columns:
            df = df.rename(
                columns={
                    "日期": "date",
                    "开盘": "open",
                    "收盘": "close",
                    "最高": "high",
                    "最低": "low",
                    "成交量": "volume",
                    "成交额": "amount",
                }
            )
        if "date" not in df.columns:
            return pd.DataFrame()
        df["date"] = pd.to_datetime(df["date"])
        for col in ["open", "high", "low", "close", "volume", "amount"]:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            else:
                df[col] = 0.0
        df = df.sort_values("date").reset_index(drop=True)
        return df

    def get_ashare_history(
        self,
        symbol: str,
        start: Optional[str] = None,
        end: Optional[str] = None,
        adjust: str = "qfq",
        refresh: bool = False,
    ) -> pd.DataFrame:
        logger = logging.getLogger("mindgo")
        cached = self._load_cache(symbol)
        if refresh and symbol in self._failed_symbols:
            self._failed_symbols.discard(symbol)
        if symbol in self._failed_symbols and (cached is None or cached.empty):
            return self._empty_frame()
        if cached is not None and not cached.empty and not refresh:
            cached_start = cached["date"].min()
            cached_end = cached["date"].max()
            start_dt = pd.to_datetime(start) if start else cached_start
            end_dt = pd.to_datetime(end) if end else cached_end
            if start_dt >= cached_start and end_dt <= cached_end:
                return self._filter_range(cached, start, end)
            need_frames = [cached]
            if start_dt < cached_start:
                fetch_end = (cached_start - pd.Timedelta(days=1)).strftime("%Y%m%d")
                logger.info(
                    f"缓存区间不足，补拉历史: {symbol} {start_dt.date()}~{cached_start.date()}"
                )
                try:
                    part = self._fetch_history(
                        symbol,
                        start_dt.strftime("%Y%m%d"),
                        fetch_end,
                        adjust,
                    )
                except Exception:
                    part = None
                part = self._normalize_history_df(part) if part is not None else pd.DataFrame()
                if not part.empty:
                    need_frames.append(part)
            if end_dt > cached_end:
                fetch_start = (cached_end + pd.Timedelta(days=1)).strftime("%Y%m%d")
                logger.info(
                    f"缓存区间不足，补拉历史: {symbol} {cached_end.date()}~{end_dt.date()}"
                )
                try:
                    part = self._fetch_history(
                        symbol,
                        fetch_start,
                        end_dt.strftime("%Y%m%d"),
                        adjust,
                    )
                except Exception:
                    part = None
                part = self._normalize_history_df(part) if part is not None else pd.DataFrame()
                if not part.empty:
                    need_frames.append(part)
            merged = pd.concat(need_frames, ignore_index=True)
            merged = self._normalize_history_df(merged)
            merged = merged.drop_duplicates("date").reset_index(drop=True)
            self._save_cache(symbol, merged)
            return self._filter_range(merged, start, end)
        if refresh:
            logger.info(f"强制刷新历史数据: {symbol}")
        try:
            df = self._fetch_history(
                symbol,
                "19900101" if refresh else start,
                datetime.now().strftime("%Y%m%d") if refresh else end,
                adjust,
            )
        except Exception:
            if cached is not None:
                logger.warning(f"数据拉取失败，使用缓存: {symbol}")
                return self._filter_range(cached, start, end)
            df = None
        if df is None or df.empty:
            if cached is not None:
                logger.warning(f"未获取到数据，使用缓存: {symbol}")
                return self._filter_range(cached, start, end)
            logger.warning(
                f"未获取到数据，且无缓存: {symbol} source={self.config.data_source}"
            )
            self._failed_symbols.add(symbol)
            return self._empty_frame()
        df = self._normalize_history_df(df)
        if df.empty:
            logger.warning(
                f"未获取到数据，且无缓存: {symbol} source={self.config.data_source}"
            )
            self._failed_symbols.add(symbol)
            return self._empty_frame()
        self._failed_symbols.discard(symbol)
        logger.info(f"保存缓存: {self._cache_path(symbol)}")
        self._save_cache(symbol, df)
        return self._filter_range(df, start, end)

    def load_cached(self, symbol: str) -> Optional[pd.DataFrame]:
        return self._load_cache(symbol)

    def _cache_path(self, symbol: str) -> Path:
        return self.ashare_dir / f"{symbol}.csv"

    def _load_cache(self, symbol: str) -> Optional[pd.DataFrame]:
        path = self._cache_path(symbol)
        if not path.exists():
            return None
        df = pd.read_csv(path)
        df["date"] = pd.to_datetime(df["date"])
        return df

    def _save_cache(self, symbol: str, df: pd.DataFrame) -> None:
        path = self._cache_path(symbol)
        df.to_csv(path, index=False)

    def _filter_range(
        self, df: pd.DataFrame, start: Optional[str], end: Optional[str]
    ) -> pd.DataFrame:
        if df.empty:
            return df
        if start:
            df = df[df["date"] >= pd.to_datetime(start)]
        if end:
            df = df[df["date"] <= pd.to_datetime(end)]
        return df.reset_index(drop=True)

    def _empty_frame(self) -> pd.DataFrame:
        return pd.DataFrame(
            columns=["date", "open", "high", "low", "close", "volume", "amount"]
        )
