from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

import pandas as pd

from .engine import BacktestEngine
from .types import Bar, BarDict, Context, Order, Trade

_ENGINE: Optional[BacktestEngine] = None


def set_engine(engine: BacktestEngine) -> None:
    global _ENGINE
    _ENGINE = engine


def get_context() -> Context:
    if _ENGINE is None:
        raise RuntimeError("Engine not initialized")
    return _ENGINE.context


class _Logger:
    def __init__(self):
        self._logger = logging.getLogger("mindgo")

    def info(self, msg: str) -> None:
        self._logger.info(msg)

    def warn(self, msg: str) -> None:
        self._logger.warning(msg)

    def error(self, msg: str) -> None:
        self._logger.error(msg)


log = _Logger()


def setup_logger(log_dir: Path, level: str = "INFO") -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("mindgo")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    file_handler = logging.FileHandler(log_dir / "backtest.log")
    file_handler.setFormatter(fmt)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(fmt)
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)


@dataclass
class PerShare:
    type: str
    cost: float
    min_trade_cost: float = 0.0


@dataclass
class PriceSlippage:
    slippage: float


def set_log_level(level: str) -> None:
    logging.getLogger("mindgo").setLevel(getattr(logging, level.upper(), logging.INFO))


def set_benchmark(symbol: str) -> None:
    get_context().benchmark = symbol


def set_commission(commission: Any) -> None:
    ctx = get_context()
    if isinstance(commission, PerShare):
        ctx._config["commission"] = commission.cost
    elif isinstance(commission, (int, float)):
        ctx._config["commission"] = float(commission)


def set_slippage(slippage: Any) -> None:
    ctx = get_context()
    if isinstance(slippage, PriceSlippage):
        ctx._config["slippage"] = slippage.slippage
    elif isinstance(slippage, (int, float)):
        ctx._config["slippage"] = float(slippage)


def set_volume_limit(daily: float, minute: float) -> None:
    ctx = get_context()
    ctx._config["volume_limit_daily"] = daily
    ctx._config["volume_limit_minute"] = minute


def set_trade_delay(delay: int) -> None:
    get_context()._config["trade_delay"] = delay


def set_execution(*args, **kwargs) -> None:
    get_context()._config["execution"] = {"args": args, "kwargs": kwargs}


def set_subportfolios(*args, **kwargs) -> None:
    get_context()._config["subportfolios"] = {"args": args, "kwargs": kwargs}


def set_holding_stocks(*args, **kwargs) -> None:
    get_context()._config["holding_stocks"] = {"args": args, "kwargs": kwargs}


def set_option_commission(*args, **kwargs) -> None:
    get_context()._config["option_commission"] = {"args": args, "kwargs": kwargs}


def set_option_slippage(*args, **kwargs) -> None:
    get_context()._config["option_slippage"] = {"args": args, "kwargs": kwargs}


def set_margin_rate(*args, **kwargs) -> None:
    get_context()._config["margin_rate"] = {"args": args, "kwargs": kwargs}


def set_discount_rate(*args, **kwargs) -> None:
    get_context()._config["discount_rate"] = {"args": args, "kwargs": kwargs}


def set_dividend_mode(*args, **kwargs) -> None:
    get_context()._config["dividend_mode"] = {"args": args, "kwargs": kwargs}


def subscribe(symbols: Iterable[str]) -> None:
    if _ENGINE is None:
        return
    _ENGINE.subscribe(list(symbols))


def unsubscribe(symbols: Iterable[str]) -> None:
    if _ENGINE is None:
        return
    _ENGINE.unsubscribe(list(symbols))


def get_current(inst_id_list: Iterable[str]) -> Dict[str, Bar]:
    ctx = get_context()
    if _ENGINE is None or _ENGINE._current_strategy is None:
        return {}
    bar_dict = {}
    for data in _ENGINE._current_strategy.datas:
        if data._name in inst_id_list:
            bar_dict[data._name] = Bar(
                order_book_id=data._name,
                datetime=data.datetime.datetime(0),
                open=float(data.open[0]),
                high=float(data.high[0]),
                low=float(data.low[0]),
                close=float(data.close[0]),
                volume=float(data.volume[0]),
                amount=float(data.close[0] * data.volume[0]),
            )
    ctx.current_dt = (
        list(bar_dict.values())[0].datetime if bar_dict else ctx.current_dt
    )
    return bar_dict


def history(
    symbol_list: Union[str, Iterable[str]],
    fields: Union[str, Iterable[str]],
    bar_count: int,
    fre_step: str,
    skip_paused: bool = False,
    fq: Optional[str] = "pre",
    df: bool = True,
    is_panel: bool = False,
    **kwargs,
):
    """
    同花顺 API 风格的 history 接口
    symbol_list: str或list，标的代码
    fields: list，数据字段
    bar_count: int，历史长度
    fre_step: str，时间步长 '1d'/'1m'
    skip_paused: bool，是否跳过停牌 (暂未实现)
    fq: str，复权选项 'pre'/'post'/None (暂只支持前复权/无复权，视数据源而定)
    df: bool
    is_panel: bool
    """
    if _ENGINE is None:
        return pd.DataFrame() if df else {}
    
    ctx = get_context()
    
    # 兼容旧参数 (如果用户还是按旧的调用)
    # 旧参数签名: count, unit, field, security_list
    # 如果第一个参数是 int，说明是旧调用
    if isinstance(symbol_list, int):
        # 映射旧参数到新参数
        _count = symbol_list
        _unit = fields
        _field = bar_count
        _security_list = fre_step
        
        symbol_list = _security_list
        fields = _field
        bar_count = _count
        fre_step = _unit
        
    # 统一化 symbol_list
    is_single_symbol = isinstance(symbol_list, str)
    if is_single_symbol:
        symbol_list = [symbol_list]
    
    # 统一化 fields
    if isinstance(fields, str):
        fields = [fields]
        
    results = {}
    for symbol in symbol_list:
        cached = _ENGINE.data_provider.load_cached(symbol)
        if cached is None or cached.empty:
            cached = _ENGINE.data_provider.get_ashare_history(
                symbol, start=_ENGINE.config.start, end=_ENGINE.config.end, refresh=False
            )
        
        if cached.empty:
            if is_panel or df:
                results[symbol] = pd.DataFrame(columns=fields)
            else:
                results[symbol] = {f: np.array([]) for f in fields}
            continue
            
        if ctx.current_dt is not None:
            cutoff = pd.to_datetime(ctx.current_dt)
            # 模拟回测：不包含未来数据
            # 如果是日频 '1d'，通常不包含当日数据(handle_bar时当日未收盘)？
            # 同花顺文档：取日频历史行情时，不包含当前bar的数据
            # 但在Backtrader中，next()是在bar收盘后调用的，所以应该包含当前bar的数据
            cached = cached[cached["date"] <= cutoff]
            
        # 截取最后 bar_count 行
        # 确保字段存在
        valid_fields = [f for f in fields if f in cached.columns]
        # 如果有 'datetime' 或 'date' 但没在 fields 里，可能需要索引处理
        # 这里简单处理：直接取值
        
        data_slice = cached[valid_fields].tail(bar_count)
        
        if not df:
            # 返回 dict(key=field, value=ndarray)
            results[symbol] = {f: data_slice[f].values for f in valid_fields}
        else:
            # 返回 DataFrame
            # 重置索引为日期? 同花顺返回的 DF index 是日期
            if "date" in cached.columns:
                data_slice.index = cached.loc[data_slice.index, "date"]
            results[symbol] = data_slice
            
    # 构造返回值
    # 1. symbol_list为list，is_panel为True时，返回pd.Panel (pandas已移除Panel，用Dict[str, DataFrame]模拟)
    if not is_single_symbol and is_panel:
        return results # Dict[symbol, DataFrame]
        
    # 2. symbol_list为list，df为True，is_panel为False时，返回dict(symbol -> DataFrame)
    if not is_single_symbol and df and not is_panel:
        return results
        
    # 3. symbol_list为list，df为False，is_panel为False时，返回dict(symbol -> dict(field -> ndarray))
    if not is_single_symbol and not df:
        return results

    # 4. symbol_list为str，df为True时，返回pd.DataFrame
    if is_single_symbol and df:
        return results[symbol_list[0]]
        
    # 5. symbol_list为str，df为False时，返回dict(field -> ndarray)
    if is_single_symbol and not df:
        return results[symbol_list[0]]
        
    return results


def history_future(*args, **kwargs):
    return pd.DataFrame()


def history_ticks(*args, **kwargs):
    return pd.DataFrame()


def order(order_book_id: str, amount: int) -> Optional[str]:
    if _ENGINE is None:
        return None
    return _ENGINE.place_order(order_book_id, amount)


def order_value(order_book_id: str, value: float) -> Optional[str]:
    bars = get_current([order_book_id])
    bar = bars.get(order_book_id)
    if bar is None:
        return None
    amount = int(value / bar.close)
    return order(order_book_id, amount)


def order_percent(order_book_id: str, percent: float) -> Optional[str]:
    ctx = get_context()
    value = ctx.portfolio.total_value * percent
    return order_value(order_book_id, value)


def order_target(order_book_id: str, amount: int) -> Optional[str]:
    ctx = get_context()
    current = ctx.portfolio.positions.get(order_book_id)
    current_amount = current.quantity if current else 0
    delta = amount - current_amount
    return order(order_book_id, delta)


def order_target_value(order_book_id: str, value: float) -> Optional[str]:
    bars = get_current([order_book_id])
    bar = bars.get(order_book_id)
    if bar is None:
        return None
    target_amount = int(value / bar.close)
    return order_target(order_book_id, target_amount)


def order_target_percent(order_book_id: str, percent: float) -> Optional[str]:
    ctx = get_context()
    value = ctx.portfolio.total_value * percent
    return order_target_value(order_book_id, value)


def order_future(*args, **kwargs):
    return None


def order_option(*args, **kwargs):
    return None


def order_fund(*args, **kwargs):
    return None


def redeem_fund(*args, **kwargs):
    return None


def order_close_today(*args, **kwargs):
    return None


def get_orders(order_id: Optional[str] = None, order_book_id: Optional[str] = None):
    if _ENGINE is None:
        return []
    orders = list(_ENGINE._orders.values())
    if order_id:
        orders = [o for o in orders if o.id == order_id]
    if order_book_id:
        orders = [o for o in orders if o.order_book_id == order_book_id]
    return orders


def get_open_orders(order_book_id: Optional[str] = None):
    orders = get_orders(order_book_id=order_book_id)
    return [o for o in orders if o.status not in {"completed", "canceled"}]


def get_tradelogs(order_book_id: Optional[str] = None):
    if _ENGINE is None:
        return []
    trades = _ENGINE._trades
    if order_book_id:
        trades = [t for t in trades if t.order_book_id == order_book_id]
    return trades


def get_order(order_id: str):
    orders = get_orders(order_id=order_id)
    return orders[0] if orders else None


def cancel_order(order_or_id: Any) -> bool:
    if _ENGINE is None:
        return False
    order_id = order_or_id.id if isinstance(order_or_id, Order) else str(order_or_id)
    return _ENGINE.cancel_order(order_id)


def cancel_order_all() -> int:
    orders = get_open_orders()
    success = 0
    for order in orders:
        if cancel_order(order.id):
            success += 1
    return success


def run_daily(func: Callable, date_rule: Optional[int] = None, **kwargs) -> None:
    if _ENGINE:
        _ENGINE.schedule(func, "daily", date_rule)


def run_weekly(func: Callable, date_rule: Optional[int] = None, **kwargs) -> None:
    if _ENGINE:
        _ENGINE.schedule(func, "weekly", date_rule)


def run_monthly(func: Callable, date_rule: Optional[int] = None, **kwargs) -> None:
    if _ENGINE:
        _ENGINE.schedule(func, "monthly", date_rule)


def record(**kwargs) -> None:
    ctx = get_context()
    ctx.recorded.append({"datetime": ctx.current_dt, **kwargs})


def get_datetime() -> datetime:
    return get_context().current_dt or datetime.now()


def get_last_datetime() -> datetime:
    return get_context().current_dt or datetime.now()


def get_last_tick(*args, **kwargs):
    return None


def get_tick(*args, **kwargs):
    return None


def query(*fields):
    return Query(list(fields))


class Query:
    def __init__(self, fields: List[Any]):
        self.fields = fields
        self.filters = []
        self._limit = None
        self._order_by = None

    def filter(self, *args, **kwargs):
        self.filters.extend(args)
        return self

    def limit(self, value: int):
        self._limit = value
        return self

    def order_by(self, *args):
        self._order_by = args
        return self


def run_query(query_object: Query):
    return pd.DataFrame()


def get_fundamentals(query_object: Query, date: Optional[str] = None, **kwargs):
    return pd.DataFrame()


def get_open_api(*args, **kwargs):
    class _OpenApi:
        def get_iwencai(self, *a, **k):
            return {}

    return _OpenApi()


def query_iwencai(*args, **kwargs):
    return pd.DataFrame()


def get_iwencai(*args, **kwargs):
    return None


def get_trade_days(start_date: str = None, end_date: str = None):
    if _ENGINE is None:
        return []
    if _ENGINE.context.universe:
        symbol = _ENGINE.context.universe[0]
        df = _ENGINE.data_provider.get_ashare_history(symbol)
        dates = df["date"].dt.date.tolist()
        return dates
    return []


def get_all_trade_days():
    return get_trade_days()


def get_price(*args, **kwargs):
    return pd.DataFrame()


def get_price_future(*args, **kwargs):
    return pd.DataFrame()


def get_all_securities(*args, **kwargs):
    return pd.DataFrame()


def get_security_info(*args, **kwargs):
    return {}


def get_index_list(*args, **kwargs):
    return []


def get_index_stocks(*args, **kwargs):
    return []


def get_index_weight(*args, **kwargs):
    return pd.DataFrame()


def get_concept_stocks(*args, **kwargs):
    return []


def get_concept_relate(*args, **kwargs):
    return pd.DataFrame()


def get_industry_stocks(*args, **kwargs):
    return []


def get_industry_relate(*args, **kwargs):
    return pd.DataFrame()


def get_symbol_industry(*args, **kwargs):
    return pd.DataFrame()


def Symbol_Industry(*args, **kwargs):
    return pd.DataFrame()


def get_sfactor_data(*args, **kwargs):
    return pd.DataFrame()


def get_extras(*args, **kwargs):
    return pd.DataFrame()


def get_stats(*args, **kwargs):
    return pd.DataFrame()


def get_mtss(*args, **kwargs):
    return pd.DataFrame()


def get_money_flow_step(*args, **kwargs):
    return pd.DataFrame()


def get_resistance_support(*args, **kwargs):
    return pd.DataFrame()


def get_call_auction(*args, **kwargs):
    return pd.DataFrame()


def get_candle_stick(*args, **kwargs):
    return pd.DataFrame()


def get_future_code(*args, **kwargs):
    return None


def get_futures_dominate(*args, **kwargs):
    return None


def get_futures_info(*args, **kwargs):
    return pd.DataFrame()


def get_option_code(*args, **kwargs):
    return None


def notify_push(*args, **kwargs):
    return None


def enable_profile(*args, **kwargs):
    return None


def enable_open_bar(*args, **kwargs):
    return None


def list_file(*args, **kwargs):
    return []


def read_file(*args, **kwargs):
    return ""


def write_file(*args, **kwargs):
    return None


def remove_file(*args, **kwargs):
    return None


def copy_file(*args, **kwargs):
    return None


def import_cpyfile(*args, **kwargs):
    return None


def compile_pyfile(*args, **kwargs):
    return None


def reg_signal(*args, **kwargs):
    return None


def test_day(*args, **kwargs):
    return None


def test_week(*args, **kwargs):
    return None


def test_month(*args, **kwargs):
    return None


def optimized_weight(*args, **kwargs):
    return {}


class OptimizePort:
    def __init__(self, stock_return, trade_date, return_expect, **kwargs):
        self.stock_return = stock_return
        self.trade_date = trade_date
        self.return_expect = return_expect
        self._constraints = []

    def add_constraint(self, con_type, args=()):
        self._constraints.append((con_type, args))

    def optimized_weight(self):
        if isinstance(self.stock_return, dict):
            keys = list(self.stock_return.keys())
        elif isinstance(self.stock_return, pd.Series):
            keys = list(self.stock_return.index)
        else:
            keys = []
        if not keys:
            return {}
        weight = 1.0 / len(keys)
        return {k: weight for k in keys}


def optmize(*args, **kwargs):
    return None


def get_big(*args, **kwargs):
    return pd.DataFrame()


def custom_sector(*args, **kwargs):
    return []


def in_(*args, **kwargs):
    return None


def desc(*args, **kwargs):
    return None


def normalize_symbol(*args, **kwargs):
    return None


def error(*args, **kwargs):
    return None


def warn(*args, **kwargs):
    return None


def info(*args, **kwargs):
    return None


def keys(*args, **kwargs):
    return []


def head(*args, **kwargs):
    return None


def to_frame(*args, **kwargs):
    return pd.DataFrame()


def sample(*args, **kwargs):
    return None


def mean(*args, **kwargs):
    return None


def datetime(*args, **kwargs):
    return None


def strftime(*args, **kwargs):
    return None


__all__ = [
    "log",
    "set_engine",
    "setup_logger",
    "set_benchmark",
    "set_commission",
    "set_slippage",
    "set_volume_limit",
    "set_trade_delay",
    "set_execution",
    "set_subportfolios",
    "set_holding_stocks",
    "set_option_commission",
    "set_option_slippage",
    "set_margin_rate",
    "set_discount_rate",
    "set_dividend_mode",
    "subscribe",
    "unsubscribe",
    "history",
    "history_future",
    "history_ticks",
    "get_current",
    "order",
    "order_value",
    "order_percent",
    "order_target",
    "order_target_value",
    "order_target_percent",
    "order_future",
    "order_option",
    "order_fund",
    "redeem_fund",
    "order_close_today",
    "get_orders",
    "get_order",
    "get_open_orders",
    "get_tradelogs",
    "cancel_order",
    "cancel_order_all",
    "run_daily",
    "run_weekly",
    "run_monthly",
    "record",
    "get_datetime",
    "get_last_datetime",
    "get_last_tick",
    "get_tick",
    "query",
    "run_query",
    "get_fundamentals",
    "get_open_api",
    "query_iwencai",
    "get_iwencai",
    "get_trade_days",
    "get_all_trade_days",
    "get_price",
    "get_price_future",
    "get_all_securities",
    "get_security_info",
    "get_index_list",
    "get_index_stocks",
    "get_index_weight",
    "get_concept_stocks",
    "get_concept_relate",
    "get_industry_stocks",
    "get_industry_relate",
    "get_symbol_industry",
    "Symbol_Industry",
    "get_sfactor_data",
    "get_extras",
    "get_stats",
    "get_mtss",
    "get_money_flow_step",
    "get_resistance_support",
    "get_call_auction",
    "get_candle_stick",
    "get_future_code",
    "get_futures_dominate",
    "get_futures_info",
    "get_option_code",
    "notify_push",
    "enable_profile",
    "enable_open_bar",
    "list_file",
    "read_file",
    "write_file",
    "remove_file",
    "copy_file",
    "import_cpyfile",
    "compile_pyfile",
    "reg_signal",
    "test_day",
    "test_week",
    "test_month",
    "optimized_weight",
    "OptimizePort",
    "optmize",
    "get_big",
    "custom_sector",
    "in_",
    "desc",
    "normalize_symbol",
    "error",
    "warn",
    "info",
    "keys",
    "head",
    "to_frame",
    "sample",
    "mean",
    "datetime",
    "strftime",
    "PerShare",
    "PriceSlippage",
]
