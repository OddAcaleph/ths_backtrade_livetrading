from mindgo_api import *
import numpy as np
import pandas as pd


DEFAULT_SYMBOLS = ["000300.SH"]

# ==============================
# 初始化
# ==============================
def init(context):
    set_benchmark('000300.SH')
    set_commission(PerShare(type='stock', cost=0.0001, min_trade_cost=0))
    set_slippage(PriceSlippage(0.002))
    set_execution('close')  # 所有交易收盘价执行

    context.max_position_ratio = 0.20
    context.hold_info = {}

    context.osc_days = 120  # 6个月震荡


    # 全A股股票池
   # sh_main  = [f"60{i:04d}.SH" for i in range(1000)]
    sh_main = ["600000.SH", "600036.SH", "000001.SZ"]
    # sh_601   = [f"601{i:04d}.SH" for i in range(1000)]
    # sh_603   = [f"603{i:04d}.SH" for i in range(1000)]
    # sh_605   = [f"605{i:04d}.SH" for i in range(1000)]
    # kechuang = [f"688{i:03d}.SH" for i in range(1000)]

    # sz_main  = [f"000{i:03d}.SZ" for i in range(1000)]
    # sz_001   = [f"001{i:03d}.SZ" for i in range(1000)]
    # sz_002   = [f"002{i:03d}.SZ" for i in range(1000)]
    # chuangye = [f"300{i:03d}.SZ" for i in range(1000)]
    # chuang2  = [f"301{i:03d}.SZ" for i in range(1000)]

    context.stock_pool = sh_main

    # context.stock_pool = sh_main + sh_601 + sh_603 + sh_605 + kechuang + \
    #                      sz_main + sz_001 + sz_002 + chuangye + chuang2
    subscribe(context.stock_pool)


# ==============================
# 主逻辑
# ==============================
def handle_bar(context, bar_dict):

    total_value = context.portfolio.total_value
    max_per_stock = total_value * context.max_position_ratio
    osc_days = context.osc_days

    # ==============================
    # 买入逻辑
    # ==============================
    for stock in context.stock_pool:

        if stock in context.portfolio.positions:
            continue

        try:
            hist = history(stock, ['open','close','high','low','volume'], 500, '1d')
        except:
            continue

        if len(hist) < 300:
            continue

        close = hist['close']
        high  = hist['high']
        low   = hist['low']
        vol   = hist['volume']

        avg100 = vol.rolling(100).mean()

        # ===== 一、寻找高量堆 =====
        found_heap = False
        P_ref = None

        for i in range(100, len(hist) - osc_days - 10):

            window = hist.iloc[i:i+10]
            avg100_window = avg100.iloc[i]

            if avg100_window <= 0:
                continue

            big_days = window[window['volume'] >= avg100_window * 3]

            if len(big_days) >= 3:

                Vmax = window['volume'].max()
                idx_vmax = window['volume'].idxmax()
                P_ref = close.loc[idx_vmax]

                after_window = hist.iloc[i+10:-osc_days]

                if len(after_window) == 0:
                    continue

                if (after_window['volume'] > Vmax * 0.6).any():
                    continue

                found_heap = True
                break

        if not found_heap or P_ref is None:
            continue


        # ===== 二、6个月震荡 =====
        recent = hist.iloc[-osc_days:]

        if (recent['close'] > P_ref).sum() < 0.6 * osc_days:
            continue

        if recent['high'].max() > P_ref * 1.2:
            continue

        if recent['low'].min() < P_ref * 0.8:
            continue

        L_range = recent['low'].min()


        # ===== 三、买入信号 =====
        today = hist.iloc[-1]
        yesterday = hist.iloc[-2]

        if today['close'] <= today['open']:
            continue

        if today['volume'] <= yesterday['volume']:
            continue

        if today['high'] <= yesterday['high']:
            continue

        price = today['close']

        if price > P_ref * 1.1:
            continue

        amount = int(max_per_stock / price / 100) * 100

        if amount > 0:
            order(stock, amount)
            context.hold_info[stock] = {
                'buy_price': price,
                'stop_price': L_range
            }


    # ==============================
    # 卖出逻辑
    # ==============================
    for stock in list(context.portfolio.positions.keys()):

        try:
            hist = history(stock, ['open','close','volume'], 120, '1d')
        except:
            continue

        info = context.hold_info.get(stock)
        if info is None:
            continue

        buy_price = info['buy_price']
        stop_price = info['stop_price']

        close_now = hist['close'].iloc[-1]
        open_now  = hist['open'].iloc[-1]
        close_yesterday = hist['close'].iloc[-2]
        vol_now   = hist['volume'].iloc[-1]
        avg100    = hist['volume'].rolling(100).mean().iloc[-1]

        # ===== ① 跌停强制卖出 =====
        if close_now <= close_yesterday * 0.9:
            order_target(stock, 0)
            context.hold_info.pop(stock, None)
            continue

        # ===== ② 止损 =====
        if close_now <= stop_price:
            order_target(stock, 0)
            context.hold_info.pop(stock, None)
            continue

        # ===== ③ 止盈 =====
        profit = (close_now - buy_price) / buy_price

        if profit >= 0.15:

            if close_now < open_now and \
               vol_now >= avg100 * 2 and \
               vol_now > hist['volume'].iloc[-2]:

                order_target(stock, 0)
                context.hold_info.pop(stock, None)
