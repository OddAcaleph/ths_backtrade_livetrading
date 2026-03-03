from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Dict, List, Optional
import uuid

import backtrader as bt
import pandas as pd

from .data import DataConfig, DataProvider
from .types import Bar, BarDict, Context, Order, Portfolio, StockPosition, Trade, PriceSlippage, FixedSlippage, PerShare, PerTrade, RunInfo, StockAccount


@dataclass
class EngineConfig:
    start: str
    end: str
    cash: float
    data_dir: Path
    log_dir: Path
    output_dir: Path
    refresh_data: bool = False
    data_source: str = "akshare"
    tushare_token: Optional[str] = None


class BacktestEngine:
    def __init__(self, config: EngineConfig):
        self.config = config
        self.context = Context()
        
        # 初始化 RunInfo
        start_dt = datetime.strptime(config.start, "%Y-%m-%d")
        end_dt = datetime.strptime(config.end, "%Y-%m-%d")
        self.context.run_info = RunInfo(
            start_date=start_dt.date(),
            end_date=end_dt.date(),
            frequency="1d", # 默认日频
            stock_starting_cash=config.cash,
            future_starting_cash=0.0,
            benchmark=None
        )
        
        # 初始化 Portfolio 和 StockAccount
        stock_account = StockAccount(
            available_cash=config.cash,
            frozen_cash=0.0,
            market_value=0.0,
            total_value=config.cash,
            positions={},
            pnl=0.0
        )
        
        self.context.portfolio = Portfolio(
            available_cash=config.cash,
            frozen_cash=0.0,
            total_value=config.cash,
            market_value=0.0,
            starting_value=config.cash,
            start_date=start_dt.date(),
            stock_account=stock_account,
            positions=stock_account.positions, # 引用同一个 positions 字典
            pnl=0.0,
            returns=0.0
        )
        
        self.context._config = {
            "commission": 0.0,
            "slippage": 0.0,
            "volume_limit_daily": None,
            "volume_limit_minute": None,
        }
        self.data_provider = DataProvider(
            DataConfig(
                data_dir=config.data_dir,
                data_source=config.data_source,
                tushare_token=config.tushare_token,
            )
        )
        self.cerebro = bt.Cerebro()
        self._strategy_functions: Dict[str, Callable] = {}
        self._current_strategy: Optional[bt.Strategy] = None
        self._orders: Dict[str, Order] = {}
        self._trades: List[Trade] = []
        self._equity_curve: List[dict] = []
        self._scheduled: List[dict] = []
        self._subscribed: List[str] = []
        self._pre_init_done: bool = False

    def set_strategy_functions(self, functions: Dict[str, Callable]) -> None:
        self._strategy_functions = functions

    def subscribe(self, symbols: List[str]) -> None:
        for symbol in symbols:
            if symbol not in self._subscribed:
                self._subscribed.append(symbol)
        self.context.universe = list(self._subscribed)

    def unsubscribe(self, symbols: List[str]) -> None:
        self._subscribed = [s for s in self._subscribed if s not in symbols]
        self.context.universe = list(self._subscribed)

    def schedule(self, func: Callable, rule: str, day: Optional[int]) -> None:
        self._scheduled.append({"func": func, "rule": rule, "day": day})

    def place_order(self, symbol: str, amount: int) -> Optional[str]:
        if self._current_strategy is None:
            return None
        
        # --- 负资产熔断机制 ---
        if self.context.portfolio.total_value <= 1.0 and amount > 0:
            return None

        # --- 禁止卖空机制 ---
        # 如果是卖出操作 (amount < 0)
        if amount < 0:
            # 获取当前持仓
            position = self.context.portfolio.positions.get(symbol)
            if position is None or position.quantity <= 0:
                # 没有持仓，禁止卖空
                return None
            
            # 卖出数量不能超过持仓数量
            if abs(amount) > position.quantity:
                amount = -position.quantity # 修正为全部卖出
        
        # --- 买入资金检查 ---
        if amount > 0:
             if self.context.portfolio.cash <= 0:
                 return None

        data = self._get_data_by_symbol(symbol)
        if data is None:
            return None
        if amount == 0:
            print(f"WARN: {symbol} 下单股数为0,订单无效.")
            return None
            
        # 使用 self._current_strategy.buy/sell 来下单，并获取订单对象
        if amount > 0:
            order = self._current_strategy.buy(data=data, size=amount)
        else:
            order = self._current_strategy.sell(data=data, size=abs(amount))
            
        if order:
            order_id = str(order.ref)
            # 记录订单
            self._orders[order_id] = Order(
                id=order_id,
                order_book_id=symbol,
                amount=amount,
                filled=0,
                price=0.0,
                side="buy" if amount > 0 else "sell",
                status="submitted",
                datetime=self.context.current_dt or datetime.now(),
            )
            return order_id
        return None

    def cancel_order(self, order_id: str) -> bool:
        if self._current_strategy is None:
            return False
        order = self._current_strategy.broker.get_order_by_ref(int(order_id))
        if order is None:
            return False
        self._current_strategy.cancel(order)
        return True

    def pre_init(self) -> None:
        if self._pre_init_done:
            return
        init_fn = self._strategy_functions.get("init")
        if init_fn:
            init_fn(self.context)
        self._pre_init_done = True

    def run(self) -> dict:
        if "init" in self._strategy_functions:
            self._strategy_functions["init"](self.context)

        self._configure_cerebro()
        result = self.cerebro.run()
        if result:
            self._current_strategy = result[0]
        return {
            "equity_curve": self._equity_curve,
            "orders": list(self._orders.values()),
            "trades": self._trades,
            "context": self.context,
        }

    def _configure_cerebro(self) -> None:
        self.cerebro.broker.setcash(self.config.cash)

        # 1. 配置滑点 (Slippage)
        # 获取用户在 init 中设置的滑点参数
        slippage_config = self.context._config.get("slippage")
        if isinstance(slippage_config, PriceSlippage):
            # PriceSlippage(0.001) -> perc=0.001
            # 必须开启 slip_open=True，否则开盘价成交时不滑点，与现实不符 (实盘集合竞价/开盘也有冲击成本)
            self.cerebro.broker.set_slippage_perc(perc=slippage_config.perc, slip_open=True)
        elif isinstance(slippage_config, FixedSlippage):
            self.cerebro.broker.set_slippage_fixed(fixed=slippage_config.amount, slip_open=True)
        else:
            # 默认滑点
            self.cerebro.broker.set_slippage_perc(perc=0.001, slip_open=True) 

        # 2. 配置手续费 (Commission)
        # 获取用户在 init 中设置的手续费参数
        commission_config = self.context._config.get("commission")
        
        # 默认手续费配置 (万3)
        stock_commission = 0.0003
        stamp_duty = 0.001
        
        if isinstance(commission_config, PerShare):
            # PerShare(type='stock', cost=0.0003)
            if commission_config.type == 'stock':
                stock_commission = commission_config.cost
        
        # 自定义 A股 佣金方案
        class AShareCommission(bt.CommInfoBase):
            params = (
                ('stocklike', True),
                ('commtype', bt.CommInfoBase.COMM_PERC),
                ('percabs', True), 
                ('stamp_duty', 0.001), # 印花税
            )

            def _getcommission(self, size, price, pseudoexec):
                if size > 0: # 买入
                    return size * price * self.p.commission
                elif size < 0: # 卖出
                    comm = abs(size) * price * (self.p.commission + self.p.stamp_duty)
                    return comm
                return 0.0

        comminfo = AShareCommission(commission=stock_commission, stamp_duty=stamp_duty)
        self.cerebro.broker.addcommissioninfo(comminfo)

        # Pre-load data with 365 days warmup period
        start_dt = datetime.strptime(self.config.start, "%Y-%m-%d")
        warmup_days = 365
        data_start_dt = start_dt - timedelta(days=warmup_days)
        data_start_str = data_start_dt.strftime("%Y-%m-%d")

        for symbol in self._subscribed:
            df = self.data_provider.get_ashare_history(
                symbol, data_start_str, self.config.end, refresh=self.config.refresh_data
            )
            if df.empty:
                continue
            feed = bt.feeds.PandasData(
                dataname=df.set_index("date")[["open", "high", "low", "close", "volume"]]
            )
            feed.plotinfo.plotname = symbol
            self.cerebro.adddata(feed, name=symbol)
        self.cerebro.addstrategy(
            self._create_strategy_class(),
            engine=self,
            functions=self._strategy_functions,
        )

    def _get_data_by_symbol(self, symbol: str):
        if self._current_strategy is None:
            return None
        for data in self._current_strategy.datas:
            if data._name == symbol:
                return data
        return None

    def _create_strategy_class(self):
        engine = self

        class MindgoStrategy(bt.Strategy):
            params = (("engine", None), ("functions", None))

            def __init__(self):
                self.engine = self.p.engine
                self.functions = self.p.functions or {}
                self.engine._current_strategy = self
                self._last_date = None

            def start(self):
                init_fn = self.functions.get("init")
                if init_fn and not self.engine._pre_init_done:
                    init_fn(self.engine.context)

            def notify_order(self, order):
                order_id = str(order.ref)
                if order_id in self.engine._orders:
                    od = self.engine._orders[order_id]
                    od.status = order.getstatusname().lower()
                    od.filled = int(order.executed.size)
                    od.price = float(order.executed.price or 0.0)
                    od.datetime = self.engine.context.current_dt or datetime.now()
                    on_order = self.functions.get("on_order")
                    if on_order:
                        on_order(self.engine.context, od)

            def notify_trade(self, trade):
                if not trade.isclosed:
                    return
                trade_id = str(uuid.uuid4())
                symbol = trade.data._name
                tr = Trade(
                    id=trade_id,
                    order_id=str(trade.ref),
                    order_book_id=symbol,
                    amount=int(trade.size),
                    price=float(trade.price),
                    side="buy" if trade.size > 0 else "sell",
                    datetime=self.engine.context.current_dt or datetime.now(),
                )
                self.engine._trades.append(tr)
                on_trade = self.functions.get("on_trade")
                if on_trade:
                    on_trade(self.engine.context, tr)

            def next(self):
                dt = self.datas[0].datetime.datetime(0)
                self.engine.context.current_dt = dt
                
                # --- 关键修复：在执行策略逻辑前，先同步 Broker 的最新状态到 Context ---
                self._update_portfolio(dt)
                
                # Check warmup period
                if dt.date() < self.engine.context.run_info.start_date:
                    return

                if self._last_date != dt.date():
                    before_trading = self.functions.get("before_trading")
                    if before_trading:
                        before_trading(self.engine.context)
                    open_auction = self.functions.get("open_auction")
                    if open_auction:
                        bar_dict = self._build_bar_dict()
                        open_auction(self.engine.context, bar_dict)
                bar_dict = self._build_bar_dict()
                handle_bar = self.functions.get("handle_bar")
                if handle_bar:
                    handle_bar(self.engine.context, bar_dict)
                self._run_schedule(dt)
                after_trading = self.functions.get("after_trading")
                if after_trading:
                    after_trading(self.engine.context)
                # self._update_portfolio(dt) # 移到最前面了
                self._last_date = dt.date()

            def _build_bar_dict(self) -> BarDict:
                bar_dict = BarDict()
                for data in self.datas:
                    bar = Bar(
                        order_book_id=data._name,
                        datetime=data.datetime.datetime(0),
                        open=float(data.open[0]),
                        high=float(data.high[0]),
                        low=float(data.low[0]),
                        close=float(data.close[0]),
                        volume=float(data.volume[0]),
                        amount=float(data.close[0] * data.volume[0]),
                    )
                    bar_dict[data._name] = bar
                return bar_dict

            def _run_schedule(self, dt: datetime) -> None:
                for rule in self.engine._scheduled:
                    if rule["rule"] == "daily":
                        rule["func"](self.engine.context, self._build_bar_dict())
                    elif rule["rule"] == "weekly":
                        if dt.weekday() == (rule["day"] or 0):
                            rule["func"](self.engine.context, self._build_bar_dict())
                    elif rule["rule"] == "monthly":
                        if dt.day == (rule["day"] or 1):
                            rule["func"](self.engine.context, self._build_bar_dict())

            def _update_portfolio(self, dt: datetime) -> None:
                broker = self.engine.cerebro.broker
                total_value = float(broker.getvalue())
                cash = float(broker.getcash())
                market_value = total_value - cash
                
                # 更新 Portfolio
                pf = self.engine.context.portfolio
                pf.total_value = total_value
                pf.available_cash = cash
                pf.market_value = market_value
                pf.pnl = total_value - pf.starting_value
                pf.returns = total_value / pf.starting_value - 1.0 if pf.starting_value != 0 else 0.0
                pf.datetime = dt
                
                # 更新 StockAccount (假设所有资金都在股票账户)
                sa = pf.stock_account
                if sa:
                    sa.total_value = total_value
                    sa.available_cash = cash
                    sa.market_value = market_value
                    sa.pnl = pf.pnl
                
                # 更新 Positions
                positions = {}
                for data in self.datas:
                    size = int(self.getposition(data).size)
                    if size == 0:
                        continue
                    price = float(data.close[0])
                    # Backtrader 的 price 是平均开仓成本
                    cost_price = float(self.getposition(data).price) 
                    
                    market_val = price * size
                    pnl = (price - cost_price) * size
                    
                    # 构造 StockPosition
                    pos = StockPosition(
                        symbol=data._name,
                        amount=size,
                        available_amount=size, # T+1 暂未严格模拟，假设全部可用
                        pnl=pnl,
                        market_value=market_val,
                        cost_basis=cost_price,
                        last_price=price,
                        pre_price=price, # 暂无前收盘价，用现价代替
                        datetime=dt,
                        position_days=0, # 暂未追踪持仓天数
                        profit_rate=(price - cost_price) / cost_price if cost_price != 0 else 0.0,
                        draw_down=0.0,
                        markup=0.0
                    )
                    positions[data._name] = pos
                
                # 同步 positions 到 Portfolio 和 StockAccount
                pf.positions = positions
                if sa:
                    sa.positions = positions

                # Only record equity curve within the backtest period
                if dt.date() >= self.engine.context.run_info.start_date:
                    self.engine._equity_curve.append(
                        {"date": dt, "value": total_value, "cash": cash}
                    )

        return MindgoStrategy
