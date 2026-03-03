from mindgo_api import *
import pandas as pd
import numpy as np

# ==========================================
# 缠论入门全指南：从分型到买卖点的实战教学 - 策略实现
# ==========================================
#
# 核心理论总结 (Summary of Core Theory):
# 1. 基本构件 (Components):
#    - 分型 (Fractal): 顶分型 (Top) 和 底分型 (Bottom).
#    - 笔 (Bi): 连接相邻的顶底分型，过滤微小波动 (至少5根K线包含顶底).
#    - 线段 (Segment): 由笔构成 (本策略简化为笔中枢).
#    - 中枢 (Center): 连续三笔重叠部分构成中枢 (ZG=min(highs), ZD=max(lows)).
#    - 走势类型 (Trend Type): 盘整 (1个中枢), 趋势 (2个以上同向中枢).
#
# 2. 终结信号 - 背驰 (Divergence):
#    - 力度衰竭 (Force Exhaustion): 价格创新高/低，但MACD面积/高度减小.
#    - 趋势背驰 (Trend Divergence): 发生在趋势末端，对应第一类买卖点.
#    - 盘整背驰 (Consolidation Divergence): 发生在盘整离开段，对应第二类买卖点.
#
# 3. 三类买卖点 (3 Buy/Sell Points):
#    - 第一类买点 (1B): 下跌趋势背驰点 (趋势终结).
#    - 第二类买点 (2B): 1B后的第一次回调不破低 (确认).
#    - 第三类买点 (3B): 突破中枢后的回踩不触及中枢ZG (加速).
#
# 4. 风险控制 (Risk Control):
#    - 止损: 买入理由消失 (1B破低, 3B回中枢).
#    - 仓位: 分批入场 (1B试探, 2B加仓, 3B满仓).
#
# ==========================================

class ChanlunGuide:
    def __init__(self, data_df):
        """
        :param data_df: 包含 open, high, low, close 的 DataFrame
        """
        self.df = data_df.copy()
        self.df.columns = [c.lower() for c in self.df.columns]
        
        # 0. 计算MACD指标 (辅助判断背驰)
        self._calculate_macd()

        # 1. K线包含处理 (Standard Inclusion Handling)
        self.merged_bars = self._merge_bars(self.df)
        
        # 2. 识别分型 (Fractals)
        self.fenxing = self._find_fenxing(self.merged_bars)
        
        # 3. 识别笔 (Bi) + 计算力度
        self.bi_list = self._find_bi(self.merged_bars, self.fenxing)
        
        # 4. 识别中枢 (Centers) - 简化版：三笔重叠
        self.centers = self._find_centers(self.bi_list)
        
        # 5. 识别买卖点 (Buy/Sell Points)
        self.buy_sell_points = self._find_bs_points(self.bi_list, self.centers)

    def _calculate_macd(self):
        """计算MACD指标 (12, 26, 9)"""
        close = self.df['close']
        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        self.df['diff'] = ema12 - ema26
        self.df['dea'] = self.df['diff'].ewm(span=9, adjust=False).mean()
        self.df['macd'] = (self.df['diff'] - self.df['dea']) * 2

    def _merge_bars(self, df):
        """K线包含处理"""
        bars = []
        if df.empty: return []
        raw_bars = df.to_dict('records')
        current_bar = raw_bars[0].copy(); current_bar['index'] = 0
        bars.append(current_bar)
        direction = 1 
        
        for i in range(1, len(raw_bars)):
            next_bar = raw_bars[i].copy()
            prev_bar = bars[-1]
            # 判断包含: High_next <= High_prev AND Low_next >= Low_prev (或反之)
            is_included = (next_bar['high'] <= prev_bar['high'] and next_bar['low'] >= prev_bar['low']) or \
                          (next_bar['high'] >= prev_bar['high'] and next_bar['low'] <= prev_bar['low'])
            
            if is_included:
                if direction == 1: # 向上趋势，取高高 (High=max, Low=max)
                    prev_bar['high'] = max(prev_bar['high'], next_bar['high'])
                    prev_bar['low'] = max(prev_bar['low'], next_bar['low'])
                else: # 向下趋势，取低低 (High=min, Low=min)
                    prev_bar['high'] = min(prev_bar['high'], next_bar['high'])
                    prev_bar['low'] = min(prev_bar['low'], next_bar['low'])
                prev_bar['date'] = next_bar.get('date', prev_bar.get('date')) # 更新时间为最新
            else:
                if next_bar['high'] > prev_bar['high'] and next_bar['low'] > prev_bar['low']:
                    direction = 1
                elif next_bar['high'] < prev_bar['high'] and next_bar['low'] < prev_bar['low']:
                    direction = -1
                next_bar['index'] = i
                bars.append(next_bar)
        return bars

    def _find_fenxing(self, bars):
        """识别顶底分型"""
        fx = []
        for i in range(1, len(bars) - 1):
            p, c, n = bars[i-1], bars[i], bars[i+1]
            if c['high'] > p['high'] and c['high'] > n['high'] and c['low'] > p['low'] and c['low'] > n['low']:
                fx.append({'type': 'top', 'bar': c, 'idx_in_merged': i})
            elif c['low'] < p['low'] and c['low'] < n['low'] and c['high'] < p['high'] and c['high'] < n['high']:
                fx.append({'type': 'bottom', 'bar': c, 'idx_in_merged': i})
        return fx

    def _find_bi(self, bars, fenxing):
        """识别笔 (Bi)"""
        bi_list = []
        if not fenxing: return bi_list
        
        curr_start = fenxing[0]
        for i in range(1, len(fenxing)):
            fx = fenxing[i]
            # 必须一顶一底 (Must be Top-Bottom or Bottom-Top)
            if fx['type'] == curr_start['type']:
                # 同向延续，更新极值
                if (fx['type'] == 'top' and fx['bar']['high'] > curr_start['bar']['high']) or \
                   (fx['type'] == 'bottom' and fx['bar']['low'] < curr_start['bar']['low']):
                    curr_start = fx
                continue
                
            # 顶底之间至少间隔3根K线 (idx差 >= 4), 满足一笔的基本定义
            if abs(fx['idx_in_merged'] - curr_start['idx_in_merged']) >= 4:
                # 验证顶底高低关系 (Top High > Bottom High, Top Low > Bottom Low)
                if (curr_start['type'] == 'top' and fx['bar']['low'] < curr_start['bar']['high']) or \
                   (curr_start['type'] == 'bottom' and fx['bar']['high'] > curr_start['bar']['low']):
                    
                    # === 计算MACD力度 ===
                    start_idx = curr_start['bar']['index']
                    end_idx = fx['bar']['index']
                    segment_macd = self.df.iloc[start_idx:end_idx+1]['macd']
                    macd_area = segment_macd.abs().sum()
                    
                    bi = {
                        'start': curr_start,
                        'end': fx,
                        'type': 'down' if curr_start['type'] == 'top' else 'up',
                        'high': max(curr_start['bar']['high'], fx['bar']['high']),
                        'low': min(curr_start['bar']['low'], fx['bar']['low']),
                        'macd_area': macd_area,
                        'index': len(bi_list)
                    }
                    bi_list.append(bi)
                    curr_start = fx
        return bi_list

    def _find_centers(self, bi_list):
        """识别中枢 (Center): 连续三笔重叠"""
        centers = []
        if len(bi_list) < 3: return centers
        
        i = 0
        while i < len(bi_list) - 2:
            b1, b2, b3 = bi_list[i], bi_list[i+1], bi_list[i+2]
            
            # ZG: 中枢高点 = min(Highs)
            # ZD: 中枢低点 = max(Lows)
            zg = min(b1['high'], b2['high'], b3['high'])
            zd = max(b1['low'], b2['low'], b3['low'])
            
            if zg > zd: # 存在重叠
                center = {
                    'zg': zg,
                    'zd': zd,
                    'start_bi_idx': i,
                    'end_bi_idx': i+2,
                    'type': 'up' if b1['type'] == 'up' else 'down'
                }
                
                # 中枢延伸 (Extending the center)
                j = i + 3
                while j < len(bi_list):
                    b_next = bi_list[j]
                    # 如果后续笔触及中枢区间，视为延伸
                    if (b_next['low'] < zg and b_next['high'] > zd): 
                        center['end_bi_idx'] = j
                        j += 1
                    else:
                        break
                
                centers.append(center)
                i = j - 1
            else:
                i += 1
        return centers

    def _find_bs_points(self, bi_list, centers):
        """识别三类买卖点"""
        points = []
        if not centers or not bi_list: return points
        
        last_center = centers[-1]
        last_bi = bi_list[-1]
        
        # 只判断最后一笔
        
        # === 1. 第一类买卖点 (趋势背驰) ===
        if last_bi['index'] == last_center['end_bi_idx']:
            entry_bi_idx = last_center['start_bi_idx']
            entry_bi = bi_list[entry_bi_idx]
            out_bi = last_bi
            
            # 1B: 向下离开中枢，创新低，MACD力度背驰
            if out_bi['type'] == 'down' and out_bi['low'] < last_center['zd']:
                if out_bi['macd_area'] < entry_bi['macd_area']:
                    points.append({'type': '1B', 'desc': '一买: 趋势背驰', 'price': out_bi['low']})
            
            # 1S: 向上离开中枢，创新高，MACD力度背驰
            elif out_bi['type'] == 'up' and out_bi['high'] > last_center['zg']:
                if out_bi['macd_area'] < entry_bi['macd_area']:
                    points.append({'type': '1S', 'desc': '一卖: 趋势背驰', 'price': out_bi['high']})

        # === 2. 第二类买卖点 (回调确认) ===
        # 假设前一笔是1买/1卖
        if len(bi_list) >= 3:
            prev_bi = bi_list[-2]
            
            # 2B: 前一笔向上(反弹)，当前笔向下(回测)且不破前低
            if last_bi['type'] == 'down' and prev_bi['type'] == 'up':
                prev_low = bi_list[-3]['low'] # 之前的低点 (假设是1B点)
                if last_bi['low'] > prev_low:
                     points.append({'type': '2B', 'desc': '二买: 回调不破低', 'price': last_bi['low']})
            
            # 2S: 前一笔向下，当前笔向上且不破前高
            if last_bi['type'] == 'up' and prev_bi['type'] == 'down':
                prev_high = bi_list[-3]['high']
                if last_bi['high'] < prev_high:
                    points.append({'type': '2S', 'desc': '二卖: 反弹不破高', 'price': last_bi['high']})

        # === 3. 第三类买卖点 (突破回踩) ===
        # 当前笔必须在离开中枢之后 (index > end_bi_idx)
        # 且前一笔是离开中枢的笔
        if last_bi['index'] > last_center['end_bi_idx']:
            # 3B: 向上离开中枢后，向下回踩，最低点 > ZG
            if last_bi['type'] == 'down' and last_bi['low'] > last_center['zg']:
                 # 确保确实是离开中枢后的第一回踩 (简化判断)
                 if bi_list[-2]['high'] > last_center['zg']:
                    points.append({'type': '3B', 'desc': '三买: 突破回踩不破中枢', 'price': last_bi['low']})
            
            # 3S: 向下离开中枢后，向上回抽，最高点 < ZD
            if last_bi['type'] == 'up' and last_bi['high'] < last_center['zd']:
                 if bi_list[-2]['low'] < last_center['zd']:
                    points.append({'type': '3S', 'desc': '三卖: 跌破回抽不过中枢', 'price': last_bi['high']})
                    
        return points

# ==========================================
# 策略执行逻辑 (Strategy Execution)
# ==========================================

def init(context):
    # 如果没有通过命令行指定标的，则使用默认标的 (600111.SH)
    if not context.universe:
        subscribe(["600000.SH",]) # "600036.SH", "600000.SH", "000001.SZ"
    
    set_benchmark("000300.SH")
    set_commission(PerShare(type="stock", cost=0.0005))
    set_slippage(PriceSlippage(0.005))

def handle_bar(context, bar_dict):
    current_date = context.portfolio.datetime.strftime("%Y-%m-%d")
    
    for symbol in context.universe:
        if symbol not in bar_dict: continue
        
        # 获取持仓
        position = context.portfolio.positions.get(symbol)
        has_position = position and position.quantity > 0
        pos_value = position.market_value if has_position else 0.0
        
        # 获取历史数据 (过去500天)
        try:
            history_df = history(symbol_list=symbol, fields=["open", "high", "low", "close"], bar_count=500, fre_step="1d", df=True)
        except Exception as e:
            log.warn(f"[{current_date}] 获取历史数据失败: {e}")
            continue
        
        if history_df.empty or len(history_df) < 100:
            continue

        # 执行缠论分析
        cl = ChanlunGuide(history_df)
        
        # 获取最新的买卖点信号
        # 注意：这里取最后一个信号。实际上可能一个bar内同时触发多个信号吗？
        # 通常只会触发当前笔的结束信号。
        last_signal = cl.buy_sell_points[-1] if cl.buy_sell_points else None
        
        if last_signal:
            signal_type = last_signal['type']
            current_price = bar_dict[symbol].close
            
            # 卖出逻辑 (1S, 2S, 3S)
            if signal_type in ['1S', '2S', '3S']:
                if has_position:
                    order_target_percent(symbol, 0.0)
                    
                    # 获取当前账户信息
                    total_value = context.portfolio.total_value
                    cash = context.portfolio.available_cash
                    
                    # 估算卖出金额 (Market Value)
                    sell_amount = pos_value
                    
                    log.info(f"[{current_date}] [{symbol}] 卖出信号 ({last_signal['desc']}) 现价: {current_price:.2f} | "
                             f"卖出金额: {sell_amount:.2f} | 账户总资产: {total_value:.2f} | 可用现金: {cash:.2f}")
            
            # 买入逻辑 (1B, 2B, 3B)
            elif signal_type in ['1B', '2B', '3B']:
                # 资金管理：分批建仓 (Position Sizing)
                # 修改资金分配逻辑：将资金平分给每个标的，避免废单
                
                # 获取当前账户信息
                total_value = context.portfolio.total_value
                # 计算每个标的的最大目标持仓比例
                # 例如 3 个标的，每个最大 33%
                max_weight_per_stock = 0.98 / len(context.universe) if context.universe else 0.98
                
                target_pct = 0.0
                if signal_type == '1B': target_pct = 0.3 * max_weight_per_stock
                elif signal_type == '2B': target_pct = 0.6 * max_weight_per_stock
                elif signal_type == '3B': target_pct = 0.95 * max_weight_per_stock
                
                # 执行买入
                # 即使已经有仓位，如果触发更强的信号，也会加仓
                order_target_percent(symbol, target_pct)
                
                cash = context.portfolio.available_cash
                # 估算买入金额 (Target Value - Current Value)
                target_value = total_value * target_pct
                buy_amount = max(0, target_value - pos_value)
                
                log.info(f"[{current_date}] [{symbol}] 买入信号 ({last_signal['desc']}) 现价: {current_price:.2f} 目标仓位: {target_pct*100:.2f}% | "
                         f"计划买入金额: {buy_amount:.2f} | 持仓市值: {pos_value:.2f} | 账户总资产: {total_value:.2f} | 可用现金: {cash:.2f}")

