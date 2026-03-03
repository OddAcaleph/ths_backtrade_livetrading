from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional, Any


@dataclass
class Bar:
    order_book_id: str
    datetime: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float = 0.0


@dataclass
class Tick:
    order_book_id: str
    datetime: datetime
    last: float
    volume: float = 0.0


@dataclass
class Order:
    id: str
    order_book_id: str
    amount: int
    filled: int
    price: float
    side: str
    status: str
    datetime: datetime


@dataclass
class Trade:
    id: str
    order_id: str
    order_book_id: str
    amount: int
    price: float
    side: str
    datetime: datetime


@dataclass
class RunInfo:
    start_date: datetime
    end_date: datetime
    frequency: str
    stock_starting_cash: float
    future_starting_cash: float = 0.0
    benchmark: Optional[str] = None

@dataclass
class StockPosition:
    symbol: str
    amount: int
    available_amount: int
    pnl: float
    market_value: float
    cost_basis: float
    last_price: float
    pre_price: float
    datetime: datetime
    position_days: int
    profit_rate: float
    draw_down: float = 0.0
    markup: float = 0.0
    
    # 兼容旧代码访问
    @property
    def order_book_id(self):
        return self.symbol
        
    @property
    def quantity(self):
        return self.amount
        
    @property
    def avg_cost(self):
        return self.cost_basis

@dataclass
class StockAccount:
    available_cash: float
    frozen_cash: float
    market_value: float
    total_value: float
    positions: Dict[str, StockPosition] = field(default_factory=dict)
    pnl: float = 0.0

@dataclass
class Portfolio:
    available_cash: float
    frozen_cash: float
    total_value: float
    market_value: float = 0.0
    positions: Dict[str, StockPosition] = field(default_factory=dict)
    pnl: float = 0.0
    returns: float = 0.0
    starting_value: float = 0.0
    start_date: Optional[datetime] = None
    stock_account: Optional[StockAccount] = None
    future_account: Optional[Any] = None # 暂未实现
    datetime: Optional[datetime] = None
    
    # 兼容旧代码
    @property
    def cash(self):
        return self.available_cash



class BarDict(dict):
    pass


class Context:
    def __init__(self):
        # 初始化为空 Portfolio
        self.portfolio = Portfolio(
            available_cash=0.0,
            frozen_cash=0.0,
            total_value=0.0,
            market_value=0.0,
            starting_value=0.0
        )
        self.run_info: Optional[RunInfo] = None
        self.universe: List[str] = []
        self.benchmark: Optional[str] = None
        self.current_dt: Optional[datetime] = None
        self.recorded: List[dict] = []
        self._config: dict = {}

    def __getattr__(self, item):
        raise AttributeError(item)

@dataclass
class PriceSlippage:
    perc: float

@dataclass
class FixedSlippage:
    amount: float

@dataclass
class PerShare:
    type: str # 'stock', 'future', etc.
    cost: float # percentage for stock, fixed amount per share?
    min_trade_cost: float = 0.0

@dataclass
class PerTrade:
    type: str
    cost: float
