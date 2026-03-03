from mindgo_api import *


DEFAULT_SYMBOLS = ["600916.SH"]


def init(context):
    set_benchmark("000300.SH")
    set_commission(PerShare(type="stock", cost=0.0003))
    set_slippage(PriceSlippage(0.001))
    if context.universe:
        subscribe(context.universe)
        context.stock = context.universe[0]
    else:
        subscribe(["600916.SH"])
        context.stock = "600916.SH"
    context.entry_price = None


def handle_bar(context, bar_dict):
    if context.stock not in bar_dict:
        if bar_dict:
            context.stock = list(bar_dict.keys())[0]
        else:
            return
    bar = bar_dict[context.stock]
    position = context.portfolio.positions.get(context.stock)
    if position and context.entry_price is not None:
        if bar.close <= context.entry_price * 0.9 or bar.close >= context.entry_price * 1.1:
            order_target_percent(context.stock, 0.0)
            context.entry_price = None
        return
    history_df = history(
        count=11,
        unit="1d",
        field="close",
        security_list=[context.stock],
        df=True,
    )
    if history_df.empty or len(history_df) < 11:
        return
    closes = history_df[context.stock].tolist()
    down_trend = closes[-1] < closes[0]
    if down_trend:
        order_value(context.stock, context.portfolio.cash)
        context.entry_price = bar.close
