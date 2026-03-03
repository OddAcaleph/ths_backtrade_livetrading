from mindgo_api import *
import pandas as pd
import numpy as np

# ==========================================
# 缠论核心算法库 (Chanlun Lib)
# ==========================================

class Chanlun:
    def __init__(self, data_df):
        """
        初始化缠论分析器
        :param data_df: 包含 open, high, low, close 的 DataFrame
        """
        self.df = data_df.copy()
        # 确保列名小写
        self.df.columns = [c.lower() for c in self.df.columns]
        
        if 'close' not in self.df.columns:
            self.merged_bars = []
            self.fenxing = []
            self.bi_list = []
            return
        
        # 1. K线包含处理
        self.merged_bars = self._merge_bars(self.df)
        
        # 2. 识别分型
        self.fenxing = self._find_fenxing(self.merged_bars)
        
        # 3. 识别笔
        self.bi_list = self._find_bi(self.merged_bars, self.fenxing)


    def _merge_bars(self, df):
        """
        处理K线包含关系
        规则: 
        - 向上趋势: High = max(H1, H2), Low = max(L1, L2)
        - 向下趋势: High = min(H1, H2), Low = min(L1, L2)
        """
        bars = []
        if df.empty:
            return []
            
        raw_bars = df.to_dict('records')
        
        # 初始K线
        current_bar = raw_bars[0].copy()
        current_bar['index'] = 0
        bars.append(current_bar)
        
        direction = 1 # 1: 向上, -1: 向下 (默认向上)
        
        for i in range(1, len(raw_bars)):
            next_bar = raw_bars[i].copy()
            prev_bar = bars[-1]
            
            # 判断是否包含: 当前在昨天的范围内，或者昨天在当前的范围内
            is_included = (next_bar['high'] <= prev_bar['high'] and next_bar['low'] >= prev_bar['low']) or \
                          (next_bar['high'] >= prev_bar['high'] and next_bar['low'] <= prev_bar['low'])
            
            if is_included:
                # 包含处理
                if direction == 1: # 向上趋势，取高高
                    new_high = max(prev_bar['high'], next_bar['high'])
                    new_low = max(prev_bar['low'], next_bar['low'])
                else: # 向下趋势，取低低
                    new_high = min(prev_bar['high'], next_bar['high'])
                    new_low = min(prev_bar['low'], next_bar['low'])
                
                # 更新最后一根K线
                bars[-1]['high'] = new_high
                bars[-1]['low'] = new_low
                # 保留最新的时间戳以便对齐
                bars[-1]['date'] = next_bar.get('date', bars[-1].get('date'))
            else:
                # 不包含，更新趋势方向
                if next_bar['high'] > prev_bar['high'] and next_bar['low'] > prev_bar['low']:
                    direction = 1
                elif next_bar['high'] < prev_bar['high'] and next_bar['low'] < prev_bar['low']:
                    direction = -1
                # 如果是外包或其他情况，保持原方向
                
                next_bar['index'] = i
                bars.append(next_bar)
                
        return bars

    def _find_fenxing(self, bars):
        """
        识别顶分型和底分型
        """
        fx = []
        if len(bars) < 3:
            return fx
            
        for i in range(1, len(bars) - 1):
            prev = bars[i-1]
            curr = bars[i]
            next_b = bars[i+1]
            
            # 顶分型: 中间高点最高
            is_top = curr['high'] > prev['high'] and curr['high'] > next_b['high'] and \
                     curr['low'] > prev['low'] and curr['low'] > next_b['low']
            
            # 底分型: 中间低点最低
            is_bottom = curr['low'] < prev['low'] and curr['low'] < next_b['low'] and \
                        curr['high'] < prev['high'] and curr['high'] < next_b['high']
            
            if is_top:
                fx.append({'type': 'top', 'index': curr['index'], 'bar': curr, 'idx_in_merged': i})
            elif is_bottom:
                fx.append({'type': 'bottom', 'index': curr['index'], 'bar': curr, 'idx_in_merged': i})
                
        return fx

    def _find_bi(self, bars, fenxing):
        """
        识别笔 (Bi)
        规则: 顶底交替，且中间间隔至少3根合并K线 (即总长度>=5)
        """
        bi = []
        if not fenxing:
            return bi
            
        # 寻找这一笔的起点
        current_start = fenxing[0]
        
        for i in range(1, len(fenxing)):
            fx = fenxing[i]
            
            if fx['type'] == current_start['type']:
                # 同向分型，如果更优则更新起点 (更高的顶或更低的底)
                if fx['type'] == 'top':
                    if fx['bar']['high'] > current_start['bar']['high']:
                        current_start = fx
                else:
                    if fx['bar']['low'] < current_start['bar']['low']:
                        current_start = fx
            else:
                # 异向分型，检查是否成笔
                # 距离判断: 合并K线索引差值
                dist = abs(fx['idx_in_merged'] - current_start['idx_in_merged'])
                
                # 简化版: 顶底之间至少间隔3根非共用K线 (距离>=4)
                if dist >= 4:
                    # 验证: 向下笔的底必须低于顶，向上笔的顶必须高于底
                    if (current_start['type'] == 'top' and fx['bar']['low'] < current_start['bar']['high']) or \
                       (current_start['type'] == 'bottom' and fx['bar']['high'] > current_start['bar']['low']):
                        
                        bi.append({
                            'start': current_start,
                            'end': fx,
                            'type': 'down' if current_start['type'] == 'top' else 'up',
                            'high': max(current_start['bar']['high'], fx['bar']['high']),
                            'low': min(current_start['bar']['low'], fx['bar']['low'])
                        })
                        current_start = fx
                    
        return bi


# ==========================================
# 策略执行逻辑 (Strategy Execution)
# ==========================================

def init(context):
    # 如果没有通过命令行指定标的，则使用默认标的
    if not context.universe:
        subscribe(["600036.SH", "600000.SH", "000001.SZ"])
    
    # 设置环境
    set_benchmark("000300.SH")
    set_commission(PerShare(type="stock", cost=0.0003))
    set_slippage(PriceSlippage(0.001))

def handle_bar(context, bar_dict):
    for symbol in context.universe:
        if symbol not in bar_dict:
            continue
            
        bar = bar_dict[symbol]
        
        # 获取历史数据 (300天用于计算)
        try:
            history_df = history(
                count=300,
                unit="1d",
                field=["open", "high", "low", "close"],
                security_list=[symbol],
                df=True
            )
        except:
            continue
        
        if history_df.empty or len(history_df) < 50:
            continue

        # 执行缠论分析
        cl = Chanlun(history_df)
        
        if not cl.bi_list:
            continue
            
        # 获取最后一笔
        last_bi = cl.bi_list[-1]
        
        # 仓位查询
        position = context.portfolio.positions.get(symbol)
        has_position = position and position.quantity > 0
        
        # --- 交易信号 ---
        
        # 1. 买入信号
        # 逻辑: 刚刚完成了一笔向下笔 (Down Bi)，且当前价格突破了底分型的高点 (确认反转)
        if last_bi['type'] == 'down':
            bottom_fx = last_bi['end']
            confirm_price = bottom_fx['bar']['high']
            
            # 价格突破底分型上沿
            if bar.close > confirm_price and not has_position:
                order_target_percent(symbol, 0.3) # 每只仓位最大30%
                log.info(f"[{symbol}] 买入信号: 向下笔结束于 {bottom_fx['bar'].get('date', 'N/A')}. "
                         f"现价 {bar.close:.2f} > 确认价 {confirm_price:.2f}")

        # 2. 卖出信号
        # 逻辑: 刚刚完成了一笔向上笔 (Up Bi)，且当前价格跌破了顶分型的低点 (确认回调)
        elif last_bi['type'] == 'up':
            top_fx = last_bi['end']
            confirm_price = top_fx['bar']['low']
            
            # 价格跌破顶分型下沿
            if bar.close < confirm_price and has_position:
                order_target_percent(symbol, 0.0)
                log.info(f"[{symbol}] 卖出信号: 向上笔结束于 {top_fx['bar'].get('date', 'N/A')}. "
                         f"现价 {bar.close:.2f} < 确认价 {confirm_price:.2f}")
