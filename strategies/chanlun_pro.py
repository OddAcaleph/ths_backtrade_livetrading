from mindgo_api import *
import pandas as pd
import numpy as np

# ==========================================
# 缠论高级算法库 (Chanlun Pro)
# 包含：分型、笔、中枢、MACD力度、背驰、买卖点
# ==========================================

class ChanlunPro:
    def __init__(self, data_df):
        """
        :param data_df: 包含 open, high, low, close 的 DataFrame
        """
        self.df = data_df.copy()
        self.df.columns = [c.lower() for c in self.df.columns]
        
        # 0. 计算MACD指标
        self._calculate_macd()

        # 1. K线包含处理
        self.merged_bars = self._merge_bars(self.df)
        
        # 2. 识别分型
        self.fenxing = self._find_fenxing(self.merged_bars)
        
        # 3. 识别笔 (并计算MACD力度)
        self.bi_list = self._find_bi(self.merged_bars, self.fenxing)
        
        # 4. 识别中枢
        self.centers = self._find_centers(self.bi_list)
        
        # 5. 识别买卖点
        self.buy_sell_points = self._find_bs_points(self.bi_list, self.centers)

    def _calculate_macd(self):
        """计算MACD指标用于背驰判断"""
        # 使用 standard MACD (12, 26, 9)
        close = self.df['close']
        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        self.df['diff'] = ema12 - ema26
        self.df['dea'] = self.df['diff'].ewm(span=9, adjust=False).mean()
        self.df['macd'] = (self.df['diff'] - self.df['dea']) * 2

    def _merge_bars(self, df):
        """K线包含处理 (复用基础逻辑)"""
        bars = []
        if df.empty: return []
        raw_bars = df.to_dict('records')
        current_bar = raw_bars[0].copy(); current_bar['index'] = 0
        bars.append(current_bar)
        direction = 1 
        
        for i in range(1, len(raw_bars)):
            next_bar = raw_bars[i].copy()
            prev_bar = bars[-1]
            # 判断包含
            is_included = (next_bar['high'] <= prev_bar['high'] and next_bar['low'] >= prev_bar['low']) or \
                          (next_bar['high'] >= prev_bar['high'] and next_bar['low'] <= prev_bar['low'])
            
            if is_included:
                if direction == 1: # 向上趋势，高高
                    prev_bar['high'] = max(prev_bar['high'], next_bar['high'])
                    prev_bar['low'] = max(prev_bar['low'], next_bar['low'])
                else: # 向下趋势，低低
                    prev_bar['high'] = min(prev_bar['high'], next_bar['high'])
                    prev_bar['low'] = min(prev_bar['low'], next_bar['low'])
                prev_bar['date'] = next_bar.get('date', prev_bar.get('date')) # 更新时间
            else:
                if next_bar['high'] > prev_bar['high'] and next_bar['low'] > prev_bar['low']:
                    direction = 1
                elif next_bar['high'] < prev_bar['high'] and next_bar['low'] < prev_bar['low']:
                    direction = -1
                next_bar['index'] = i
                bars.append(next_bar)
        return bars

    def _find_fenxing(self, bars):
        """识别分型"""
        fx = []
        for i in range(1, len(bars) - 1):
            p, c, n = bars[i-1], bars[i], bars[i+1]
            if c['high'] > p['high'] and c['high'] > n['high'] and c['low'] > p['low'] and c['low'] > n['low']:
                fx.append({'type': 'top', 'bar': c, 'idx_in_merged': i})
            elif c['low'] < p['low'] and c['low'] < n['low'] and c['high'] < p['high'] and c['high'] < n['high']:
                fx.append({'type': 'bottom', 'bar': c, 'idx_in_merged': i})
        return fx

    def _find_bi(self, bars, fenxing):
        """识别笔 + 计算MACD力度"""
        bi_list = []
        if not fenxing: return bi_list
        
        curr_start = fenxing[0]
        for i in range(1, len(fenxing)):
            fx = fenxing[i]
            # 必须一顶一底
            if fx['type'] == curr_start['type']:
                # 同向更新极值
                if (fx['type'] == 'top' and fx['bar']['high'] > curr_start['bar']['high']) or \
                   (fx['type'] == 'bottom' and fx['bar']['low'] < curr_start['bar']['low']):
                    curr_start = fx
                continue
                
            # 顶底之间至少间隔3根K线 (idx差 >= 4)
            if abs(fx['idx_in_merged'] - curr_start['idx_in_merged']) >= 4:
                # 验证顶底高低关系
                if (curr_start['type'] == 'top' and fx['bar']['low'] < curr_start['bar']['high']) or \
                   (curr_start['type'] == 'bottom' and fx['bar']['high'] > curr_start['bar']['low']):
                    
                    # === 计算该笔的MACD力度 ===
                    # 找到该笔对应原始K线的时间范围
                    start_idx = curr_start['bar']['index']
                    end_idx = fx['bar']['index']
                    
                    # 提取该区间的MACD红绿柱
                    segment_macd = self.df.iloc[start_idx:end_idx+1]['macd']
                    # 力度定义：绝对值面积和 (也可以用高度和)
                    macd_area = segment_macd.abs().sum()
                    
                    bi = {
                        'start': curr_start,
                        'end': fx,
                        'type': 'down' if curr_start['type'] == 'top' else 'up',
                        'high': max(curr_start['bar']['high'], fx['bar']['high']),
                        'low': min(curr_start['bar']['low'], fx['bar']['low']),
                        'macd_area': macd_area, # MACD力度
                        'index': len(bi_list)
                    }
                    bi_list.append(bi)
                    curr_start = fx
        return bi_list

    def _find_centers(self, bi_list):
        """
        识别中枢 (简单重叠法)
        规则: 连续三笔重叠部分构成中枢
        """
        centers = []
        if len(bi_list) < 3: return centers
        
        i = 0
        while i < len(bi_list) - 2:
            b1, b2, b3 = bi_list[i], bi_list[i+1], bi_list[i+2]
            
            # 确定三笔的高低点
            # 只有当前三笔有重叠时才构成中枢
            # 重叠区间: max(三笔的低点) ~ min(三笔的高点)
            
            # ZG: 中枢高点 = min(前三笔的高点)
            # ZD: 中枢低点 = max(前三笔的低点)
            zg = min(b1['high'], b2['high'], b3['high'])
            zd = max(b1['low'], b2['low'], b3['low'])
            
            if zg > zd: # 存在重叠，构成中枢
                center = {
                    'zg': zg,
                    'zd': zd,
                    'start_bi_idx': i,
                    'end_bi_idx': i+2,
                    'type': 'up' if b1['type'] == 'up' else 'down' # 进入笔方向决定中枢方向
                }
                
                # 中枢延伸 (查看后续笔是否还在区间内)
                j = i + 3
                while j < len(bi_list):
                    b_next = bi_list[j]
                    # 简单规则：如果后续笔的波动范围没有完全脱离中枢(这里简化为触及中枢)
                    # 严格规则是: 只要不出现第三类买卖点，中枢就在延伸
                    if (b_next['low'] < zg and b_next['high'] > zd): 
                        center['end_bi_idx'] = j
                        j += 1
                    else:
                        break
                
                centers.append(center)
                i = j - 1 # 跳过已归入中枢的笔
            else:
                i += 1
        return centers

    def _find_bs_points(self, bi_list, centers):
        """
        识别三类买卖点
        """
        points = []
        if not centers or not bi_list: return points
        
        last_center = centers[-1]
        last_bi = bi_list[-1]
        
        # 只需要判断最后一笔是否构成买卖点
        
        # === 第一类买卖点 (背驰) ===
        # 比较：进入中枢的一笔 vs 离开中枢的一笔
        # 场景：当前是离开中枢的一笔
        if last_bi['index'] == last_center['end_bi_idx']:
            entry_bi_idx = last_center['start_bi_idx']
            entry_bi = bi_list[entry_bi_idx]
            out_bi = last_bi
            
            # 1买: 向下离开中枢，创新低，且MACD力度小于进入笔 (背驰)
            if out_bi['type'] == 'down' and out_bi['low'] < last_center['zd']:
                if out_bi['macd_area'] < entry_bi['macd_area']:
                    points.append({'type': '1B', 'desc': '一买: 趋势背驰', 'price': out_bi['low']})
            
            # 1卖: 向上离开中枢，创新高，且MACD力度小于进入笔
            elif out_bi['type'] == 'up' and out_bi['high'] > last_center['zg']:
                if out_bi['macd_area'] < entry_bi['macd_area']:
                    points.append({'type': '1S', 'desc': '一卖: 趋势背驰', 'price': out_bi['high']})

        # === 第二类买卖点 (次级别回测不创新低/高) ===
        # 场景：当前笔是针对 1买/1卖 的回测笔
        # 简化：如果前一笔是1买，当前笔向下但不破前低
        if len(bi_list) >= 3:
            prev_bi = bi_list[-2]
            # 假设 prev_bi 是潜在的一买段（这里简单判断结构）
            # 2买: 前一笔向上(反弹)，当前笔向下(回测)，且当前笔最低点 > 前前笔最低点
            if last_bi['type'] == 'down' and prev_bi['type'] == 'up':
                prev_low = bi_list[-3]['low'] # 之前的低点
                if last_bi['low'] > prev_low:
                     # 进一步：如果之前那个低点是背驰点，这里就是标准的2买
                     points.append({'type': '2B', 'desc': '二买: 底部抬高', 'price': last_bi['low']})
            
            # 2卖
            if last_bi['type'] == 'up' and prev_bi['type'] == 'down':
                prev_high = bi_list[-3]['high']
                if last_bi['high'] < prev_high:
                    points.append({'type': '2S', 'desc': '二卖: 顶部降低', 'price': last_bi['high']})

        # === 第三类买卖点 (突破中枢后的回踩) ===
        # 场景：当前笔是回踩笔，且不触及中枢
        # 判断：前一笔必须是离开中枢的笔（end_bi_idx+1），当前笔是 end_bi_idx+2
        if last_bi['index'] > last_center['end_bi_idx']:
            # 3买: 向上离开中枢后，向下回踩，最低点 > 中枢ZG
            if last_bi['type'] == 'down' and last_bi['low'] > last_center['zg']:
                 # 确保前一笔是向上离开中枢的
                 if bi_list[-2]['high'] > last_center['zg']:
                    points.append({'type': '3B', 'desc': '三买: 突破回踩不破中枢', 'price': last_bi['low']})
            
            # 3卖: 向下离开中枢后，向上回抽，最高点 < 中枢ZD
            if last_bi['type'] == 'up' and last_bi['high'] < last_center['zd']:
                 if bi_list[-2]['low'] < last_center['zd']:
                    points.append({'type': '3S', 'desc': '三卖: 跌破回抽不过中枢', 'price': last_bi['high']})
                    
        return points

# ==========================================
# 策略执行逻辑 (Strategy Execution)
# ==========================================

def init(context):
    # 如果没有通过命令行指定标的，则使用默认标的
    if not context.universe:
        subscribe(["600036.SH", "600000.SH", "000001.SZ"])
    
    # 设置环境
    set_benchmark("000300.SH")
    # 设置手续费
    set_commission(PerShare(type="stock", cost=0.0005))
    # 设置滑点
    set_slippage(PriceSlippage(0.005))

def handle_bar(context, bar_dict):
    current_date = context.portfolio.datetime.strftime("%Y-%m-%d")
    total_value = context.portfolio.total_value
    cash = context.portfolio.cash
    
    # --- 资金管理逻辑 (Shared Pool) ---
    # 多个股票共用资金池，不设单只股票硬上限，但严格控制总仓位不超标
    num_symbols = len(context.universe)
    if num_symbols == 0: return

    # 动态计算最大单只仓位：
    # 如果只有1只，最大 98%
    # 如果有多只，为了分散风险，每只最大 98% / N (或者可以更激进一点，例如 30%)
    # 这里我们采用比较激进的策略：如果 N <= 3，则每只最大 33% - 98%；如果 N=1，则 98%
    # 简单逻辑：
    if num_symbols == 1:
        max_weight_per_stock = 0.98
    else:
        # 如果有 2 只，每只 49%
        # 如果有 5 只，每只 19.6%
        max_weight_per_stock = 0.98 / num_symbols
    
    # 预先计算当日所有需要买入的信号
    buy_signals = []
    
    # 记录当前已占用的仓位比例 (用于计算剩余可用空间)
    # 注意：position.market_value 可能是昨天的，如果今天卖出了，需要动态扣除
    current_positions_value = 0.0
    
    # 第一轮循环：处理卖出，统计持仓，收集买入信号
    for symbol in context.universe:
        if symbol not in bar_dict: continue
        bar = bar_dict[symbol]
        
        # 获取持仓
        # 使用 context.portfolio.positions 获取持仓 (StockPosition 对象)
        position = context.portfolio.positions.get(symbol)
        has_position = position and position.quantity > 0
        pos_value = position.market_value if has_position else 0.0
        
        # 获取历史数据
        try:
            # 修改为符合同花顺 API 的调用方式
            # history(symbol_list, fields, bar_count, fre_step, ...)
            history_df = history(symbol_list=symbol, fields=["open", "high", "low", "close"], bar_count=500, fre_step="1d", df=True)
        except:
            current_positions_value += pos_value
            continue
        
        if history_df.empty or len(history_df) < 100:
            current_positions_value += pos_value
            continue

        # 执行缠论分析
        cl = ChanlunPro(history_df)
        last_signal = cl.buy_sell_points[-1] if cl.buy_sell_points else None
        
        signal_processed = False
        if last_signal:
            signal_type = last_signal['type']
            
            # 卖出逻辑
            if signal_type in ['1S', '2S', '3S']:
                if has_position:
                    order_target_percent(symbol, 0.0)
                    log.info(f"[{current_date}] [{symbol}] 卖出信号 ({last_signal['desc']}) 现价: {bar.close:.2f} 卖出金额: {pos_value:.2f}元")
                    # 卖出后，该仓位归零，不计入 current_positions_value
                    signal_processed = True
            
            # 买入逻辑 (暂存)
            # 为了对齐同花顺线上行为：即使已有持仓，如果信号持续，依然尝试调整仓位
            # 这会导致大量“重复买入”日志（及WARN OrderSize=0），但这是为了模拟线上逻辑
            elif signal_type in ['1B', '2B', '3B']:
                buy_signals.append({
                    'symbol': symbol,
                    'type': signal_type,
                    'desc': last_signal['desc'],
                    'price': bar.close
                })
                signal_processed = True
        
        # 如果没有卖出，则计入当前持仓占用
        if has_position and not (signal_processed and last_signal['type'] in ['1S', '2S', '3S']):
            current_positions_value += pos_value

    # --- 统一执行买入 (共享资金池) ---
    if not buy_signals: return

    # 计算当前实际剩余可用资金比例
    
    # 另一种更安全的做法：基于 Cash 计算
    # 注意：如果我们要用卖出的钱买入，必须假设资金利用率。
    # 简单起见，我们先用当前 cash。
    
    # if virtual_cash < 1000: return  <-- 移除此行，因为同花顺线上可能即使资金很少也会尝试计算（然后报WARN）
    virtual_cash = context.portfolio.cash
    
    # 对买入信号排序？例如优先买 3B？
    # 简单起见，按顺序处理
    
    for signal in buy_signals:
        symbol = signal['symbol']
        signal_type = signal['type']
        
        # 动态计算理想仓位
        # max_weight_per_stock 已经在上面根据股票数量算好了 (1只=98%, 2只=49%...)
        # 1B: 较弱，使用 60% 的分配额度
        # 2B/3B: 强势，使用 100% 的分配额度
        base_weight = 0.6 if signal_type == '1B' else 1.0
        ideal_pct = max_weight_per_stock * base_weight
        
        # 记录日志
        # log.info(f"[{current_date}] [{symbol}] 买入信号 ({signal['desc']}) 现价: {signal['price']:.2f} 目标仓位: {ideal_pct*100:.1f}%")

        order_target_percent(symbol, ideal_pct)
        log.info(f"[{current_date}] [{symbol}] 买入信号 ({signal['desc']}) 现价: {signal['price']:.2f} 目标仓位: {ideal_pct*100:.1f}%")
        
        # 注意：这里不再简单扣减 virtual_cash 并 break，而是让 order_target_percent 去处理
        # 因为我们现在是“目标仓位”逻辑，如果仓位已经够了，就不会扣钱。
        # 如果仓位不够，Backtrader 内部会处理资金检查。
        # 但我们需要防止前面把钱花光了后面没钱？
        # Backtrader 的 order_target_percent 是基于当前 value 计算的。
        # 如果前面发了单，cash 还没扣（next内），后面的单可能会透支。
        # 但鉴于我们要模拟同花顺的“无脑下单”行为，我们先这样提交。
        pass
