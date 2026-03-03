from mindgo_api import *

def init(context):
    subscribe(["600000.SH"])
    # 显式设置手续费和滑点，方便后续手工计算验证
    # 佣金：万3 (0.0003)，最低5元（这里暂未实现最低5元，按比例算）
    set_commission(PerShare(type="stock", cost=0.0003)) 
    # 滑点：千1 (0.001)
    set_slippage(PriceSlippage(0.001)) 
    context.traded = False
    context.order_id_buy = None
    context.order_id_sell = None

def handle_bar(context, bar_dict):
    current_date = context.portfolio.datetime.strftime("%Y-%m-%d")
    symbol = "600000.SH"
    bar = bar_dict[symbol]
    
    # 2024年1月3日：买入 1000 股
    if current_date == "2024-01-03" and not context.traded:
        log.info(f"=== [VERIFY] 准备买入 ===")
        log.info(f"日期: {current_date}")
        # 使用 context.portfolio.available_cash 或 .cash
        log.info(f"开盘前现金: {context.portfolio.available_cash:.4f}")
        log.info(f"当前收盘价: {bar.close:.4f}")
        
        # 下单 1000 股
        # 预期成交价 = bar.close * (1 + 0.001 滑点)
        # 预期费用 = 成交金额 * 0.0003
        context.order_id_buy = order(symbol, 1000)
        log.info(f"已提交买单: {context.order_id_buy}，数量: 1000")
        context.traded = True

    # 2024年1月15日：卖出 1000 股
    if current_date == "2024-01-15":
        log.info(f"=== [VERIFY] 准备卖出 ===")
        log.info(f"日期: {current_date}")
        position = context.portfolio.positions.get(symbol)
        log.info(f"当前持仓: {position.quantity if position else 0}")
        log.info(f"当前市值: {position.market_value if position else 0:.4f}")
        log.info(f"当前收盘价: {bar.close:.4f}")
        
        # 卖出 1000 股
        # 预期成交价 = bar.close * (1 - 0.001 滑点)
        # 预期费用 = 成交金额 * (0.0003 佣金 + 0.001 印花税)
        context.order_id_sell = order(symbol, -1000)
        log.info(f"已提交卖单: {context.order_id_sell}，数量: -1000")

def after_trading(context):
    # 打印每日结束后的资产状态，方便追踪资金变动
    current_date = context.portfolio.datetime.strftime("%Y-%m-%d")
    symbol = "600000.SH"
    pos = context.portfolio.positions.get(symbol)
    quantity = pos.quantity if pos else 0
    
    # 仅在关键日期打印
    if current_date in ["2024-01-03", "2024-01-04", "2024-01-15", "2024-01-16"]:
        log.info(f"--- [Daily Check] {current_date} ---")
        log.info(f"收盘现金: {context.portfolio.available_cash:.4f}")
        log.info(f"收盘持仓: {quantity}")
        log.info(f"资产总值: {context.portfolio.total_value:.4f}")
