
import json
import logging
import datetime
from pathlib import Path

# Setup simple logger
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger("AccountManager")

class AccountManager:
    def __init__(self, account_name, base_path="live_trading/portfolios", initial_cash=None, universe=None):
        self.base_path = Path(base_path)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.account_name = account_name
        self.file_path = self.base_path / f"{account_name}.json"
        
        self.data = {
            "cash": 1000000.0,
            "positions": {},  # {symbol: {"quantity": 0, "cost": 0.0, "market_value": 0.0}}
            "universe": [],   # Subscribed symbols
            "history": []     # Transaction history
        }
        
        if self.file_path.exists():
            self.load()
            # If parameters are provided, update existing account
            if initial_cash is not None:
                # IMPORTANT: In live simulation, updating cash on every run might reset user's trading progress
                # if the user manually specifies --cash.
                # However, the user might want to reset or inject cash.
                # If the user provides --cash, we assume they want to SET the cash to this amount (Resetting).
                # But if they just want to continue, they shouldn't provide --cash.
                
                # Based on user feedback: "03-02的时候我已经没有那么多可用现金了，我在03-01的时候已经进行了操作，你应该考虑到这个"
                # This means when running for 03-02, the cash should be what was left after 03-01.
                # BUT the user IS providing --cash 1000000 in the command line for 03-02 run!
                # This forcefully resets the cash to 1M.
                
                self.cash = float(initial_cash)
                logger.info(f"Updated cash for {account_name} to {initial_cash}")
            if universe is not None:
                current_uni = set(self.universe)
                new_uni = set(universe)
                if new_uni != current_uni:
                    self.universe = list(new_uni)
                    logger.info(f"Updated universe for {account_name} to {universe}")
        else:
            if initial_cash is not None:
                self.data["cash"] = float(initial_cash)
            if universe is not None:
                self.data["universe"] = list(set(universe))
            self.save()
            logger.info(f"Created new account: {account_name} at {self.file_path}")

    def load(self):
        try:
            with open(self.file_path, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        except Exception as e:
            logger.error(f"Failed to load account {self.account_name}: {e}")

    def save(self):
        try:
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=4, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to save account {self.account_name}: {e}")

    def delete(self):
        try:
            if self.file_path.exists():
                self.file_path.unlink()
                logger.info(f"Deleted account {self.account_name} at {self.file_path}")
                return True
            return False
        except Exception as e:
            logger.error(f"Failed to delete account {self.account_name}: {e}")
            return False

    @property
    def cash(self):
        return self.data.get("cash", 0.0)

    @cash.setter
    def cash(self, value):
        self.data["cash"] = value
        self.save()

    @property
    def positions(self):
        return self.data.get("positions", {})

    @property
    def universe(self):
        return self.data.get("universe", [])
    
    @universe.setter
    def universe(self, value):
        self.data["universe"] = list(set(value))  # unique
        self.save()

    def update_position(self, symbol, quantity_change, price, reason=""):
        """
        Execute a trade: buy or sell.
        quantity_change > 0: Buy
        quantity_change < 0: Sell
        """
        positions = self.positions
        pos = positions.get(symbol, {"quantity": 0, "cost": 0.0, "market_value": 0.0})
        
        current_qty = pos["quantity"]
        new_qty = current_qty + quantity_change
        
        cost = quantity_change * price
        
        if quantity_change > 0: # Buy
            if self.cash < cost:
                logger.error(f"Insufficient cash for {symbol}: Need {cost}, Have {self.cash}")
                return False
            self.cash -= cost
            # Average cost update could be complex, keeping it simple (Weighted Average)
            total_cost = (pos["cost"] * current_qty) + cost
            pos["cost"] = total_cost / new_qty if new_qty > 0 else 0
        else: # Sell
            if current_qty + quantity_change < 0:
                logger.error(f"Insufficient quantity for {symbol}: Need {-quantity_change}, Have {current_qty}")
                return False
            self.cash -= cost # cost is negative for sell, so we add cash back
            # Cost basis remains same per share for remaining shares
        
        pos["quantity"] = new_qty
        pos["market_value"] = new_qty * price # Update with latest price
        
        if new_qty == 0:
            if symbol in positions:
                del positions[symbol]
        else:
            positions[symbol] = pos
            
        self.data["positions"] = positions
            
        # Record transaction
        tx = {
            "date": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "symbol": symbol,
            "action": "BUY" if quantity_change > 0 else "SELL",
            "quantity": abs(quantity_change),
            "price": price,
            "amount": abs(cost),
            "reason": reason
        }
        self.data["history"].append(tx)
        self.save()
        logger.info(f"Transaction successful: {tx}")
        return True

    def update_market_values(self, current_prices):
        """Update market value of positions based on latest prices"""
        positions = self.positions
        for symbol, price in current_prices.items():
            if symbol in positions:
                quantity = positions[symbol]["quantity"]
                cost = positions[symbol]["cost"]
                market_value = quantity * price
                
                positions[symbol]["market_value"] = market_value
                
                # Calculate PnL
                total_cost = quantity * cost
                pnl = market_value - total_cost
                pnl_pct = (pnl / total_cost) if total_cost > 0 else 0.0
                
                positions[symbol]["pnl"] = pnl
                positions[symbol]["pnl_pct"] = pnl_pct
                
        self.data["positions"] = positions
        self.save()

    @property
    def total_value(self):
        mv = sum(p["market_value"] for p in self.positions.values())
        return self.cash + mv
