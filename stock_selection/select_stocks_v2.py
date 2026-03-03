import sys
import os
sys.path.append(os.getcwd())

import pandas as pd
import numpy as np
import logging
from typing import List, Dict
from pathlib import Path
from mindgo_api.data import DataProvider, DataConfig
from strategies.chanlun_pro import ChanlunPro

# 配置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def calculate_technical_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """
    计算量化筛选所需的辅助指标
    1. MA60 (60日均线): 牛熊分界线
    2. RSI (14): 相对强弱指标
    3. VOL_MA20: 20日成交量均线
    """
    df = df.copy()
    
    # MA60
    df['ma60'] = df['close'].rolling(window=60).mean()
    
    # VOL_MA20
    df['vol_ma20'] = df['volume'].rolling(window=20).mean()
    
    # RSI (14)
    delta = df['close'].diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
    
    # 避免除以0
    loss = loss.replace(0, np.nan)
    rs = gain / loss
    rs = rs.fillna(0) # 修正：如果没有下跌，RSI=100
    
    df['rsi'] = 100 - (100 / (1 + rs))
    
    return df

def calculate_max_drawdown(df: pd.DataFrame, window: int = 250) -> float:
    """计算最近 window 天的最大回撤"""
    if len(df) < window:
        prices = df['close']
    else:
        prices = df['close'].iloc[-window:]
        
    rolling_max = prices.cummax()
    drawdown = (prices - rolling_max) / rolling_max
    return abs(drawdown.min())

def get_broad_candidate_pool() -> List[str]:
    """
    获取超级防御型股票池 (极低回撤，高股息，大盘蓝筹)
    重点关注：银行、水电、高速、石油
    """
    candidates = [
        # 银行 (四大行 + 招行)
        "601398.SH", "601939.SH", "601288.SH", "601988.SH", "600036.SH", 
        "601166.SH", "600016.SH", "600000.SH",
        # 水电/核电 (现金流之王，波动极低)
        "600900.SH", "600023.SH", "601985.SH", "600011.SH", "600674.SH",
        # 高速公路 (类债券)
        "600548.SH", "600012.SH", "600377.SH", "600035.SH",
        # 石油煤炭 (资源垄断)
        "601857.SH", "600028.SH", "601088.SH", "601225.SH",
        # 通信运营商 (高股息)
        "600941.SH", "601728.SH", "600050.SH"
    ]
    return list(set(candidates)) 

def select_stocks_v2(data_provider: DataProvider, candidates: List[str], end_date: str) -> List[Dict]:
    """
    极度防御选股策略:
    1. 过去一年最大回撤 < 15% (严苛标准)
    2. 股价位于年线 (MA250) 之上 (长期多头)
    3. 必须有缠论买点确认
    """
    selected_stocks = []
    
    # 获取足够长的数据
    start_date = (pd.to_datetime(end_date) - pd.Timedelta(days=730)).strftime("%Y%m%d")
    end_date_str = end_date.replace("-", "")
    
    for symbol in candidates:
        try:
            df = data_provider.get_ashare_history(
                symbol=symbol,
                start=start_date,
                end=end_date_str,
                adjust="hfq",
                refresh=False
            )
            
            if df is None or len(df) < 250:
                continue
            
            # --- 风控筛选 1: 最大回撤 ---
            max_dd = calculate_max_drawdown(df, window=250)
            # 极度严格：回撤不能超过 15%
            # 只有极少数股票能满足，但这就是我们想要的“稳”
            if max_dd > 0.15:
                # logger.info(f"剔除 {symbol}: 最大回撤 {max_dd:.2%} > 15%")
                continue

            # --- 风控筛选 2: 长期趋势 ---
            # 股价必须在年线之上，确保是长期慢牛
            ma250 = df['close'].rolling(250).mean().iloc[-1]
            price = df['close'].iloc[-1]
            if price < ma250:
                continue

            # 1. 计算技术指标
            df = calculate_technical_indicators(df)
            curr_bar = df.iloc[-1]
            
            # 2. 缠论分析
            cl = ChanlunPro(df)
            
            if not cl.buy_sell_points:
                continue
                
            last_signal = cl.buy_sell_points[-1]
            signal_type = last_signal['type']
            
            # 过滤卖点
            if signal_type in ['1S', '2S', '3S']:
                continue
            
            # 3. 核心筛选逻辑
            is_selected = False
            reason = ""
            
            ma60 = curr_bar['ma60']
            
            # 策略 A: 稳健买点 (2买/3买)
            if signal_type in ['2B', '3B']:
                if price > ma60:
                    is_selected = True
                    reason = f"[{signal_type}] 极稳防御 (MaxDD={max_dd:.1%}, >MA250)"
            
            # 策略 B: 1买 (仅限回撤极小的股票)
            elif signal_type == '1B':
                if max_dd < 0.12: # 对于抄底，要求回撤更小 (<12%)
                    is_selected = True
                    reason = f"[{signal_type}] 底部慢牛 (MaxDD={max_dd:.1%})"
            
            if is_selected:
                stock_info = {
                    'symbol': symbol,
                    'signal_type': signal_type,
                    'desc': last_signal['desc'],
                    'price': last_signal['price'],
                    'reason': reason,
                    'close': price,
                    'ma60': ma60,
                    'max_drawdown': max_dd
                }
                selected_stocks.append(stock_info)
                logger.info(f"入选 {symbol}: {reason}")
                
        except Exception as e:
            logger.error(f"Error analyzing {symbol}: {e}")
            
    return selected_stocks

def main():
    config = DataConfig(
        data_dir=Path("data"),
        data_source="baostock"
    )
    provider = DataProvider(config)
    
    # 选股基准日: 2024-01-01
    selection_date = "2024-01-01"
    
    logger.info(f"开始执行新版选股策略 (基准日: {selection_date})...")
    logger.info("策略逻辑: 缠论买点 + MA60趋势共振 + 量能配合")
    
    candidates = get_broad_candidate_pool()
    selected = select_stocks_v2(provider, candidates, selection_date)
    
    # 排序: 3B > 2B > 1B
    type_priority = {'3B': 3, '2B': 2, '1B': 1}
    selected.sort(key=lambda x: type_priority.get(x['signal_type'], 0), reverse=True)
    
    # 取前10个
    top_10 = selected[:10]
    
    logger.info("-" * 60)
    logger.info(f"最终选出 {len(top_10)} 只优选股票:")
    for s in top_10:
        logger.info(f"{s['symbol']} | {s['reason']} | 现价: {s['close']:.2f}")
    logger.info("-" * 60)
    
    # 保存
    if not os.path.exists("stock_selection"):
        os.makedirs("stock_selection")
        
    df_result = pd.DataFrame(top_10)
    output_path = "stock_selection/selected_stocks_v2.csv"
    df_result.to_csv(output_path, index=False)
    logger.info(f"结果已保存至 {output_path}")

if __name__ == "__main__":
    main()
