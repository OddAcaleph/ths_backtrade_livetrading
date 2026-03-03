
import logging
import datetime
import argparse
import importlib.util
import pandas as pd
from pathlib import Path
import sys
import os

# Add project root to sys.path to allow importing mindgo_api
current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
if str(project_root) not in sys.path:
    sys.path.append(str(project_root))

from live_trading.account_manager import AccountManager
from live_trading.mock_env import MockEnv, LiveContext, MockLog, set_env, get_env
import mindgo_api

# Setup logger
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("LiveRunner")

def load_strategy_module(strategy_path):
    spec = importlib.util.spec_from_file_location("strategy_module", strategy_path)
    module = importlib.util.module_from_spec(spec)
    
    # Inject Mock API into module's global namespace
    module.history = get_env().history
    module.order_target_percent = get_env().order_target_percent
    module.subscribe = get_env().subscribe
    module.log = MockLog()
    
    # No-op functions
    module.set_benchmark = lambda *args: None
    module.set_commission = lambda *args: None
    module.set_slippage = lambda *args: None
    
    # Mock classes
    class MockPerShare: 
        def __init__(self, *args, **kwargs): pass
    class MockPriceSlippage:
        def __init__(self, *args, **kwargs): pass
        
    module.PerShare = MockPerShare
    module.PriceSlippage = MockPriceSlippage
    
    # Execute the module
    spec.loader.exec_module(module)

    # Re-inject after execution because imports in the module might overwrite them
    module.history = get_env().history
    module.order_target_percent = get_env().order_target_percent
    module.subscribe = get_env().subscribe
    module.log = MockLog()
    module.set_benchmark = lambda *args: None
    module.set_commission = lambda *args: None
    module.set_slippage = lambda *args: None
    
    module.PerShare = MockPerShare
    module.PriceSlippage = MockPriceSlippage

    return module

class LiveTrader:
    def __init__(self, account_name, initial_cash=None, universe=None, reset_cash=False):
        # Initialize AccountManager
        # We handle initial_cash logic here to avoid accidental resets
        self.am = AccountManager(account_name)
        
        if initial_cash is not None:
            # Only set cash if it's a forced reset or the account is effectively new (default 1M but maybe we want specific)
            # Logic: If user passes --cash, they likely want that amount.
            # But in Web UI, we might pass None to preserve existing.
            if reset_cash:
                 self.am.cash = float(initial_cash)
                 logger.info(f"Reset cash for {account_name} to {initial_cash}")
            elif self.am.data.get("cash") is None: # Should not happen as default is 1M
                 self.am.cash = float(initial_cash)
        
        if universe:
            self.am.universe = universe
            
    def update_market_values(self, env):
        if self.am.positions:
            prices = {}
            for symbol in self.am.positions:
                df = env.history(symbol, ['close'], 1, '1d')
                if not df.empty:
                    prices[symbol] = df['close'].iloc[-1]
            self.am.update_market_values(prices)

    def run_analysis(self, strategy_path, current_dt=None):
        """
        Run the strategy and return current status and recommended actions.
        Does NOT execute orders.
        """
        if current_dt is None:
            current_dt = datetime.datetime.now()
            
        context = LiveContext(self.am, current_dt=current_dt)
        env = MockEnv(context)
        set_env(env)
        
        # Load strategy
        strategy_module = load_strategy_module(strategy_path)
        
        # Init
        if hasattr(strategy_module, 'init'):
            strategy_module.init(context)
            
        # Universe override check (if strategy set one, but we have one in account)
        # Actually account universe should take precedence if set explicitly?
        # Context universe is already synced from AM in LiveContext init
        # But strategy.init might change it.
        # We sync back to AM if changed?
        if context.universe != self.am.universe:
             self.am.universe = context.universe
             
        logger.info(f"Universe: {context.universe}")
        
        # Update Market Values
        self.update_market_values(env)
        
        # Prepare Bar Data
        class Bar:
            def __init__(self, symbol, data):
                self.symbol = symbol
                self.close = data['close']
                self.open = data['open']
                self.high = data['high']
                self.low = data['low']
                self.volume = data['volume']
                
        bar_dict = {}
        for symbol in context.universe:
            df = env.history(symbol, ['open', 'high', 'low', 'close', 'volume'], 1, '1d')
            if not df.empty:
                bar_dict[symbol] = Bar(symbol, df.iloc[-1])
            else:
                logger.warning(f"No data for {symbol}, skipping")
                
        # Run handle_bar
        logger.info(f"Running strategy logic for {context.current_dt.strftime('%Y-%m-%d')}...")
        if hasattr(strategy_module, 'handle_bar'):
            strategy_module.handle_bar(context, bar_dict)
            
        # Process Orders
        orders = env.orders
        recommendations = []
        
        for i, order in enumerate(orders):
            symbol = order['symbol']
            target_pct = order['target_percent']
            reason = order['reason']
            
            current_pos = self.am.positions.get(symbol, {"quantity": 0, "market_value": 0.0})
            current_val = current_pos.get("market_value", 0.0)
            total_val = self.am.total_value
            
            target_val = total_val * target_pct
            diff_val = target_val - current_val
            
            if symbol not in bar_dict:
                continue
                
            price = bar_dict[symbol].close
            
            if price <= 0:
                continue
                
            qty_change = int(diff_val / price)
            # Round to nearest 100
            qty_change = int(qty_change / 100) * 100
            
            if abs(qty_change) < 100:
                continue
                
            action_type = "BUY" if qty_change > 0 else "SELL"
            
            recommendations.append({
                "index": i+1,
                "symbol": symbol,
                "action": action_type,
                "qty_change": qty_change, # Signed
                "quantity": abs(qty_change), # Absolute for display
                "price": price,
                "reason": reason,
                "est_value": abs(qty_change * price),
                "target_pct": target_pct
            })
            
        return {
            "cash": self.am.cash,
            "total_value": self.am.total_value,
            "positions": self.am.positions,
            "recommendations": recommendations
        }

    def execute_order(self, symbol, quantity, price, action, reason=""):
        """
        Execute a single order.
        quantity: Absolute quantity
        action: "BUY" or "SELL"
        """
        qty_change = quantity if action == "BUY" else -quantity
        return self.am.update_position(symbol, qty_change, price, reason)

# CLI Main Function
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--account", required=True, help="Account name (e.g. 'my_account')")
    parser.add_argument("--strategy", required=True, help="Path to strategy file")
    parser.add_argument("--cash", type=float, help="Initial cash (updates if exists)")
    parser.add_argument("--symbols", help="Comma separated symbols (e.g. 600000.SH,000001.SZ)")
    parser.add_argument("--date", help="Simulate run for specific date (YYYY-MM-DD)")
    args = parser.parse_args()
    
    current_dt = None
    if args.date:
        try:
            current_dt = datetime.datetime.strptime(args.date, "%Y-%m-%d")
        except ValueError:
            print("Invalid date format. Please use YYYY-MM-DD")
            sys.exit(1)
            
    universe = args.symbols.split(",") if args.symbols else None
    
    # Initialize Trader
    # CLI behavior: if --cash is provided, we reset it (compatible with previous behavior)
    reset_cash = args.cash is not None
    trader = LiveTrader(args.account, initial_cash=args.cash, universe=universe, reset_cash=reset_cash)
    
    # Run Analysis
    result = trader.run_analysis(args.strategy, current_dt=current_dt)
    
    # Print Portfolio Status
    print("\n=== Current Portfolio Status ===")
    print(f"{'Symbol':<12} {'Qty':<8} {'Cost':<10} {'Price':<10} {'MktVal':<12} {'PnL':<12} {'PnL%':<8}")
    print("-" * 80)
    
    total_pnl = 0.0
    total_cost = 0.0
    
    for symbol, pos in result["positions"].items():
        qty = pos["quantity"]
        cost = pos.get("cost", 0.0)
        mv = pos.get("market_value", 0.0)
        pnl = pos.get("pnl", 0.0)
        pnl_pct = pos.get("pnl_pct", 0.0)
        price = mv / qty if qty > 0 else 0.0
        
        total_pnl += pnl
        total_cost += (cost * qty)
        
        print(f"{symbol:<12} {qty:<8} {cost:<10.2f} {price:<10.2f} {mv:<12.2f} {pnl:<12.2f} {pnl_pct*100:<8.2f}%")
        
    print("-" * 80)
    total_pnl_pct = (total_pnl / total_cost) if total_cost > 0 else 0.0
    print(f"Total Value: {result['total_value']:.2f} (Cash: {result['cash']:.2f}) | Total PnL: {total_pnl:.2f} ({total_pnl_pct*100:.2f}%)")
    print("================================\n")
    
    # Print Recommendations
    recs = result["recommendations"]
    if not recs:
        print("No significant actions to take.")
        return
        
    print(f"\n=== Recommended Actions (Target: Next Trading Day after {current_dt.strftime('%Y-%m-%d')}) ===")
    for r in recs:
        print(f"[{r['index']}] {r['action']} {r['symbol']}: {r['quantity']} shares @ {r['price']:.2f}")
        print(f"    Reason: {r['reason']}")
        print(f"    Value: {r['est_value']:.2f} (Target: {r['target_pct']*100:.1f}%)")
        
    # Interactive Execution
    print("\nEnter action numbers to execute (comma separated, e.g. 1,3) or 'all' or 'none':")
    choice = input("> ").strip().lower()
    
    to_execute = []
    if choice == 'all':
        to_execute = recs
    elif choice == 'none' or choice == '':
        return
    else:
        try:
            indices = [int(x.strip()) for x in choice.split(",")]
            to_execute = [r for r in recs if r['index'] in indices]
        except ValueError:
            print("Invalid input.")
            return
            
    for action in to_execute:
        print(f"\nExecuting {action['symbol']} {action['quantity']} @ {action['price']:.2f}")
        print("Press Enter to confirm, or type 'edit' to modify price/quantity:")
        confirm = input("> ").strip().lower()
        
        final_qty = action['quantity']
        final_price = action['price']
        
        if confirm == 'edit':
            try:
                p_input = input(f"Enter actual price (default {final_price:.2f}): ").strip()
                if p_input:
                    final_price = float(p_input)
                
                q_input = input(f"Enter actual quantity (default {final_qty}): ").strip()
                if q_input:
                    final_qty = int(q_input)
            except ValueError:
                print("Invalid input, skipping.")
                continue
                
        success = trader.execute_order(action['symbol'], final_qty, final_price, action['action'], action['reason'])
        if success:
            print(f"Executed: {action['symbol']} {final_qty} @ {final_price:.2f}")
        else:
            print(f"Failed: {action['symbol']}")

if __name__ == "__main__":
    main()
