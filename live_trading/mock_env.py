
import logging
import datetime
import pandas as pd
import sys
from pathlib import Path

# Add project root to sys.path to allow importing mindgo_api
current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
if str(project_root) not in sys.path:
    sys.path.append(str(project_root))

from mindgo_api.data import DataProvider, DataConfig

logger = logging.getLogger("LiveEnv")

# Global Data Provider Instance
_data_provider = None

def get_data_provider():
    global _data_provider
    if _data_provider is None:
        # Default config
        config = DataConfig(
            data_dir=Path("data"),
            data_source="auto"  # Changed from "akshare" to "auto" for robustness
        )
        _data_provider = DataProvider(config)
    return _data_provider

class LiveContext:
    def __init__(self, account_manager, current_dt=None):
        self.account_manager = account_manager
        self._current_dt = current_dt
        self.universe = account_manager.universe
        self.portfolio = LivePortfolio(account_manager, context=self)
        
    @property
    def current_dt(self):
        return self._current_dt if self._current_dt else datetime.datetime.now()

class LivePortfolio:
    def __init__(self, account_manager, context=None):
        self.account_manager = account_manager
        self._context = context
        
    @property
    def datetime(self):
        if self._context:
            return self._context.current_dt
        return datetime.datetime.now()
        
    @property
    def total_value(self):
        return self.account_manager.total_value
        
    @property
    def available_cash(self):
        return self.account_manager.cash

    @property
    def cash(self):
        return self.account_manager.cash
        
    @property
    def positions(self):
        # Convert dict to MockPosition objects
        pos_dict = {}
        for symbol, data in self.account_manager.positions.items():
            pos_dict[symbol] = MockPosition(symbol, data["quantity"], data["market_value"])
        return pos_dict

class MockPosition:
    def __init__(self, symbol, quantity, market_value):
        self.symbol = symbol
        self.quantity = quantity
        self.market_value = market_value
        # self.avg_cost = ...

class MockEnv:
    def __init__(self, context):
        self.context = context
        self.orders = []
        self.logs = []

    def subscribe(self, symbols):
        if isinstance(symbols, str):
            symbols = [symbols]
        current_universe = set(self.context.universe)
        new_symbols = [s for s in symbols if s not in current_universe]
        if new_symbols:
            logger.info(f"Subscribing to new symbols: {new_symbols}")
            self.context.universe.extend(new_symbols)
            # Update account manager universe
            self.context.account_manager.universe = self.context.universe

    def history(self, symbol_list, fields, bar_count, fre_step, df=True, skip_paused=True, fq='pre', **kwargs):
        # Delegate to real data fetching
        # We need to fetch up to TODAY or specified current_dt.
        
        # Use context.current_dt as the anchor for "today"
        now = self.context.current_dt
        
        # If today is weekend, baostock might fail or return empty if we request exactly today?
        # Actually baostock returns data within range.
        
        end_date = now.strftime("%Y-%m-%d")
        
        # Start date: Roughly bar_count * 2 days ago to be safe (weekends/holidays)
        start_date = (now - datetime.timedelta(days=bar_count * 2 + 10)).strftime("%Y-%m-%d")
        
        if isinstance(symbol_list, str):
            symbol_list = [symbol_list]
            
        dfs = []
        dp = get_data_provider()
        
        for symbol in symbol_list:
            # Using 'qfq' (pre-adjusted) as per strategy requirements usually
            # Try fetching with auto source (which retries with baostock/tushare if akshare fails)
            try:
                # We can't directly call _fetch_history_auto because it's private and expects different args maybe?
                # DataProvider.get_ashare_history uses config.data_source
                # Let's temporarily switch data source if one fails? No, DataProvider handles some retries.
                
                # However, DataProvider.get_ashare_history relies on _fetch_history which uses config.data_source.
                # If config.data_source is 'akshare', it only tries akshare.
                # We should set data_source to 'auto' in DataConfig to enable fallback.
                
                # But here we just call get_ashare_history.
                # Let's enforce data availability check.
                data = dp.get_ashare_history(symbol, start_date, end_date, adjust="qfq")
            except Exception as e:
                logger.error(f"Failed to fetch data for {symbol}: {e}")
                data = None
                
            if data is None or data.empty:
                logger.warning(f"No data for {symbol} (Date Range: {start_date} ~ {end_date})")
                continue
            
            # Filter data to ensure we don't include future data relative to current_dt
            # (In case data source returns more than requested range, though get_ashare_history handles end_date)
            # But more importantly, if today is Sunday, and we ask for data, we get Friday's data.
            # That is correct behavior for "current status".
            
            # Take last bar_count
            data = data.tail(bar_count)
            last_date = data.iloc[-1]['date'] if 'date' in data.columns else 'Unknown'
            # logger.info(f"Fetched data for {symbol}: Last date = {last_date}")
            logger.info(f"Fetched {symbol} data ending at {last_date} (Requested <= {end_date})")
            dfs.append(data)
            
        if not dfs:
            return pd.DataFrame()
            
        result = pd.concat(dfs)
        if df:
            return result
        else:
            return result.to_dict('records') # Approximation

    def order_target_percent(self, symbol, target_percent):
        # Just record the intention
        # Strategy logic: order_target_percent is called BEFORE log.info
        
        self.orders.append({
            "action": "order_target_percent",
            "symbol": symbol,
            "target_percent": target_percent,
            "reason": "" # Will be filled by log_info later
        })
        logger.info(f"Recorded Order: {symbol} -> {target_percent*100:.2f}%")

    def log_info(self, msg):
        self.logs.append(msg)
        
        # Check if this log belongs to a pending order
        # We need to find the most recent order for the symbol mentioned in the log
        # AND that order should ideally not have a reason yet (or we update it).
        
        # Extract symbol from log msg? 
        # Log format: "[2026-03-02] [600036.SH] ..."
        
        # Find the last order for this symbol
        # Iterate backwards
        for i in range(len(self.orders) - 1, -1, -1):
            order = self.orders[i]
            if order["symbol"] in msg:
                # And it's a "Buy/Sell" log
                if "买入" in msg or "卖出" in msg:
                    order["reason"] = msg
                    break

    def log_warn(self, msg):
        # logger.warning(f"[Strategy Warn] {msg}") # Avoid double logging if strategy calls log.warn
        self.logs.append(msg)

    def get_last_log(self):
        return self.logs[-1] if self.logs else ""

# Global instance for injection
_current_env = None

def get_env():
    return _current_env

def set_env(env):
    global _current_env
    _current_env = env

# Mock API functions to inject
def subscribe(symbols):
    _current_env.subscribe(symbols)

def history(symbol_list, fields, bar_count, fre_step, df=True, skip_paused=True, fq='pre', **kwargs):
    return _current_env.history(symbol_list, fields, bar_count, fre_step, df, skip_paused, fq, **kwargs)

def order_target_percent(symbol, percent):
    _current_env.order_target_percent(symbol, percent)

class MockLog:
    def info(self, msg):
        _current_env.log_info(msg)
    def warn(self, msg):
        _current_env.log_warn(msg)
    def error(self, msg):
        logger.error(msg)

log = MockLog()

# Commission/Slippage mocks (no-op)
def set_commission(*args, **kwargs): pass
def set_slippage(*args, **kwargs): pass
def set_benchmark(*args, **kwargs): pass
class PerShare: 
    def __init__(self, *args, **kwargs): pass
class PriceSlippage:
    def __init__(self, *args, **kwargs): pass

