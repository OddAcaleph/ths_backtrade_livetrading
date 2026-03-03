from mindgo_api import *


def init(context):
    symbol = "600916.SH"
    set_benchmark(symbol)
    set_commission(PerShare(type="stock", cost=0.0003))
    set_slippage(PriceSlippage(0.001))
    subscribe([symbol])
    context.stock = symbol
    context.daily_signal = "hold"


def before_trading(context):
    history_df = history(
        count=5,
        unit="1d",
        field="close",
        security_list=[context.stock],
        df=True,
    )
    if history_df.empty or len(history_df) < 5:
        context.daily_signal = "hold"
        return
    closes = history_df[context.stock].tolist()
    avg_close = sum(closes) / len(closes)
    context.daily_signal = "buy" if closes[-1] < avg_close else "sell"


def handle_bar(context, bar_dict):
    bar = bar_dict[context.stock]
    if context.daily_signal == "buy" and bar.close < bar.open:
        order_value(context.stock, context.portfolio.cash * 0.2)
    elif context.daily_signal == "sell":
        order_target_percent(context.stock, 0.0)


def after_trading(context):
    record(total_value=context.portfolio.total_value)
    log.info(
        f"{get_datetime().date()} signal={context.daily_signal} total={context.portfolio.total_value:.2f}"
    )
