import sys
import os
sys.path.append(os.getcwd())

import pandas as pd
import datetime
from typing import List, Dict
import logging
from mindgo_api.data import DataProvider, DataConfig
from pathlib import Path
from strategies.chanlun_pro import ChanlunPro

# 配置日志
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def get_candidate_stocks() -> List[str]:
    """
    获取待筛选的股票池 (手动选择的一批蓝筹和成长股)
    """
    candidates = [
        "600519.SH", "000858.SZ", "600036.SH", "601318.SH", "002594.SZ", 
        "300750.SZ", "601012.SH", "002475.SZ", "300059.SZ", "600438.SH", 
        "000001.SZ", "000002.SZ", "600000.SH", "600030.SH", "600016.SH", 
        "601888.SH", "002352.SZ", "603288.SH", "300015.SZ", "002230.SZ", 
        "600276.SH", "300760.SZ", "603259.SH", "000661.SZ", "000538.SZ", 
        "600900.SH", "600009.SH", "600028.SH", "601088.SH", "601857.SH", 
        "600019.SH", "600104.SH", "600018.SH", "600050.SH", "600029.SH",
        "300686.SZ", "300033.SZ", "600570.SH", "002415.SZ", "002241.SZ" # 增加一些波动较大的票
    ]
    return candidates

def select_chanlun_stocks(data_provider: DataProvider, candidates: List[str], end_date: str) -> List[Dict]:
    """
    使用缠论策略筛选股票
    """
    selected_stocks = []
    
    # 往前推2年数据用于构建中枢
    start_date = (pd.to_datetime(end_date) - pd.Timedelta(days=730)).strftime("%Y%m%d")
    end_date_str = end_date.replace("-", "")
    
    for symbol in candidates:
        try:
            # 获取历史数据
            df = data_provider.get_ashare_history(
                symbol=symbol,
                start=start_date,
                end=end_date_str,
                adjust="hfq",
                refresh=False 
            )
            
            if df is None or len(df) < 200:
                logger.warning(f"数据不足: {symbol}")
                continue
                
            # 运行缠论分析
            cl = ChanlunPro(df)
            
            if not cl.buy_sell_points:
                continue
                
            # 获取最近的一个信号
            # 注意：buy_sell_points 是基于已完成的笔确认的
            # 我们需要检查这个信号是否是在最近发生的 (例如最近 10 个交易日内)
            
            last_signal = cl.buy_sell_points[-1]
            
            # 信号对应的价格点虽然是笔的端点，但确认信号是在分型确认之后
            # 这里简单判断：只要最后一笔构成了买点，且这一笔的结束时间接近 end_date
            
            # 由于 ChanlunPro 中没有直接保存笔的结束时间，我们需要反查
            # 这里简化逻辑：只要是买点类型，就认为符合形态
            
            if last_signal['type'] in ['1B', '2B', '3B']:
                stock_info = {
                    'symbol': symbol,
                    'signal_type': last_signal['type'],
                    'desc': last_signal['desc'],
                    'price': last_signal['price']
                }
                selected_stocks.append(stock_info)
                logger.info(f"入选 {symbol}: {last_signal['desc']} (价格: {last_signal['price']:.2f})")
                
        except Exception as e:
            logger.error(f"分析异常 {symbol}: {e}")
            
    return selected_stocks

def main():
    # 配置数据源
    config = DataConfig(
        data_dir=Path("data"),
        data_source="baostock" 
    )
    provider = DataProvider(config)
    
    # 设定筛选基准日期：2024-01-01 (作为回测的起点)
    selection_date = "2024-01-01" 
    
    logger.info(f"开始缠论选股 (基准日: {selection_date})...")
    
    candidates = get_candidate_stocks()
    selected = select_chanlun_stocks(provider, candidates, selection_date)
    
    # 排序优先级：3B > 2B > 1B
    type_priority = {'3B': 3, '2B': 2, '1B': 1}
    selected.sort(key=lambda x: type_priority.get(x['signal_type'], 0), reverse=True)
    
    # 取前10个 (如果不足10个则全部)
    top_10 = selected[:10]
    
    logger.info("-" * 50)
    logger.info(f"最终选出 {len(top_10)} 只股票:")
    for s in top_10:
        logger.info(f"{s['symbol']} | {s['desc']} | 参考价: {s['price']:.2f}")
    logger.info("-" * 50)
        
    # 保存结果
    if not os.path.exists("stock_selection"):
        os.makedirs("stock_selection")
        
    df_result = pd.DataFrame(top_10)
    output_path = "stock_selection/selected_stocks.csv"
    df_result.to_csv(output_path, index=False)
    logger.info(f"结果已保存至 {output_path}")

if __name__ == "__main__":
    main()
