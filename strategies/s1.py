from mindgo_api import *
import numpy as np
import pandas as pd
# ============================================
# 初始化函数
# ============================================
def init(context):
    # 设置基准
    symbol = "000300.SH"
    set_benchmark(symbol)
    # 设置手续费（万一免5）
    set_commission(PerShare(type='stock', cost=0.0001, min_trade_cost=0))
    # 设置滑点
    set_slippage(PriceSlippage(0.002))
    # 设置撮合机制为收盘撮合
    set_execution('close')
    # -------------------------------
    # ⚠️ 你需要手动准备全市场股票列表
    # -------------------------------
    if context.universe:
        context.stock_pool = list(context.universe)
    else:
        context.stock_pool = [
            '000300.SH'
        ]
    subscribe(context.stock_pool)
    # 记录已经买入过的股票（只买一次）
    context.bought_stocks = set()
    # 记录一级选股池
    context.level1_pool = set()
# ============================================
# 主逻辑
# ============================================
def handle_bar(context, bar_dict):
    for stock in context.stock_pool:
        # 如果已经买入过，不再重复买
        if stock in context.bought_stocks:
            continue
        # -----------------------------
        # STEP 1: 检查全局高量堆
        # -----------------------------
        hist = history(stock, ['close','high','low','volume'], 150, '1d')
        if hist is None or len(hist) < 120:
            continue
        vol = hist['volume']
        # 过去100日平均成交量
        avg_vol_100 = vol.iloc[-114:-14].mean()
        # 最近14日成交量
        recent_14 = vol.iloc[-14:]
        # 是否存在一天成交量 > 100日均量的4倍
        high_vol_days = recent_14[recent_14 > 4 * avg_vol_100]
        if len(high_vol_days) == 0:
            continue
        # 找出这14日内成交量最高那天
        max_vol_index = recent_14.idxmax()
        max_vol_high = hist.loc[max_vol_index]['high']
        # -----------------------------
        # STEP 2: 是否在 ±50% 区间震荡
        # -----------------------------
        current_price = hist['close'].iloc[-1]
        upper = max_vol_high * 1.5
        lower = max_vol_high * 0.5
        if not (lower <= current_price <= upper):
            continue
        context.level1_pool.add(stock)
        # -----------------------------
        # STEP 3: 一个月震荡结构判断
        # -----------------------------
        # 取最近30日
        last_30 = hist.tail(30)
        high_30 = last_30['high'].max()
        low_30 = last_30['low'].min()
        # 判断震荡区间是否小于30%
        if (high_30 - low_30) / low_30 > 0.3:
            continue
        # ===============================
        # 趋势拆分（简化版实现）
        # ===============================
        closes = last_30['close'].values
        # 计算涨跌方向序列
        diff = np.diff(closes)
        direction = np.sign(diff)
        # 统计趋势段
        trends = []
        current_dir = direction[0]
        length = 1
        for d in direction[1:]:
            if d == current_dir:
                length += 1
            else:
                trends.append((current_dir, length))
                current_dir = d
                length = 1
        trends.append((current_dir, length))
        if len(trends) < 4:
            continue
        # 最近两个下跌趋势低点价差 < 10%
        lows = []
        highs = []
        for i, (d, l) in enumerate(trends):
            if d < 0:
                lows.append(l)
            if d > 0:
                highs.append(l)
        if len(lows) < 2 or len(highs) < 2:
            continue
        # 这里用价格判断（简化处理）
        last_two_lows = sorted(last_30['low'])[:2]
        if abs(last_two_lows[0] - last_two_lows[1]) / last_two_lows[0] > 0.1:
            continue
        # 上涨趋势高点差不超过20%
        sorted_highs = sorted(last_30['high'], reverse=True)[:2]
        if abs(sorted_highs[0] - sorted_highs[1]) / sorted_highs[1] > 0.2:
            continue
        # -----------------------------
        # 买入信号
        # -----------------------------
        today_vol = hist['volume'].iloc[-1]
        yesterday_vol = hist['volume'].iloc[-2]
        today_close = hist['close'].iloc[-1]
        yesterday_close = hist['close'].iloc[-2]
        if today_vol > yesterday_vol and today_close > yesterday_close:
            # 买入等额资金
            cash = context.portfolio.cash
            price = today_close
            amount = int(cash / price / 100) * 100
            if amount > 0:
                order(stock, amount)
                context.bought_stocks.add(stock)
    # ========================================
    # 卖出逻辑
    # ========================================
    for stock in list(context.portfolio.positions.keys()):
        hist = history(stock, ['close','volume','low'], 120, '1d')
        if hist is None or len(hist) < 100:
            continue
        today_vol = hist['volume'].iloc[-1]
        yesterday_vol = hist['volume'].iloc[-2]
        today_close = hist['close'].iloc[-1]
        yesterday_close = hist['close'].iloc[-2]
        avg_vol_100 = hist['volume'].iloc[-100:].mean()
        # 条件1：放量绿柱（高于前日 且 >100日4倍 且 收跌）
        if (today_vol > yesterday_vol and 
            today_vol > 4 * avg_vol_100 and
            today_close < yesterday_close):
            order_target(stock, 0)
            continue
        # 条件2：跌破中枢最低点（这里用30日最低近似）
        mid_low = hist['low'].iloc[-30:].min()
        if today_close < mid_low:
            order_target(stock, 0)
