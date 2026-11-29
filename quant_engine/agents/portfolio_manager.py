import logging
import uuid
import json
from decimal import Decimal
from typing import List, Dict, Any

logger = logging.getLogger("quant_engine.portfolio_manager")

class PortfolioManagerAgent:
    def __init__(self, portfolio_id: str, engine_context):
        self.portfolio_id = portfolio_id
        self.engine_context = engine_context
        
        # Load from database
        self.load_mandate()

    def load_mandate(self):
        # 1. Load Portfolio Main Parameters
        p_records = self.engine_context.execute_ssd_read(
            "SELECT portfolio_name, total_budget, execution_mode, max_bpr_per_trade_pct, max_portfolio_beta FROM portfolios WHERE portfolio_id = ?;",
            self.portfolio_id
        )
        if not p_records:
            raise ValueError(f"Portfolio ID {self.portfolio_id} not found in database.")
            
        p = p_records[0]
        self.name = p["portfolio_name"]
        self.total_budget = Decimal(str(p["total_budget"]))
        self.execution_mode = p.get("execution_mode", "COPILOT")
        self.max_bpr_pct = Decimal(str(p.get("max_bpr_per_trade_pct", 0.15)))
        self.max_portfolio_beta = Decimal(str(p.get("max_portfolio_beta", 400.0)))

        # 2. Load Allowed Strategies and their performance multipliers
        s_records = self.engine_context.execute_ssd_read(
            "SELECT strategy_type, starting_capital, performance_multiplier FROM strategy_capital_ledgers WHERE portfolio_id = ?;",
            self.portfolio_id
        )
        # Strategy is allowed if its starting capital > 0
        self.allowed_strategies = {r["strategy_type"] for r in s_records if Decimal(str(r["starting_capital"])) > 0}
        self.strategy_multipliers = {r["strategy_type"]: Decimal(str(r.get("performance_multiplier", 1.0000))) for r in s_records}

        # 3. Load Ticker Config
        t_records = self.engine_context.execute_ssd_read(
            "SELECT ticker_mode, allowed_tickers FROM portfolio_ticker_configs WHERE portfolio_id = ?;",
            self.portfolio_id
        )
        if t_records:
            t_conf = t_records[0]
            self.ticker_mode = t_conf.get("ticker_mode", "OPEN")
            allowed_str = t_conf.get("allowed_tickers", "")
            self.allowed_tickers = {t.strip().upper() for t in allowed_str.split(",") if t.strip()}
        else:
            self.ticker_mode = "OPEN"
            self.allowed_tickers = set()

    def evaluate_and_cherry_pick(self, global_alerts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Scans incoming global alerts, filters for mandate compliance, ranks viable trades 
        using ROM scaled by self-learned performance weights, and returns qualified rankings.
        """
        # Reload mandate to ensure we have the absolute latest parameters
        self.load_mandate()
        
        qualified_trades = []
        
        for alert in global_alerts:
            ticker = alert.get("ticker", "").strip().upper()
            strategy = alert.get("strategy", "").strip().upper()
            
            metrics = alert.get("metrics", {})
            bpr = Decimal(str(metrics.get("buying_power_reduction", 0.0)))
            premium = Decimal(str(metrics.get("net_credit", metrics.get("total_credit", 0.0))))
            
            # 🛡️ MANDATE FILTER 1: Ticker Eligibility
            if self.ticker_mode == "SPECIFIC" and ticker not in self.allowed_tickers:
                logger.debug(f"[{self.name}] Alert rejected: Ticker {ticker} not in whitelist.")
                continue
                
            # 🛡️ MANDATE FILTER 2: Strategy Eligibility
            if strategy not in self.allowed_strategies:
                logger.debug(f"[{self.name}] Alert rejected: Strategy {strategy} not allowed.")
                continue

            # 🛡️ MANDATE FILTER 3: Max BPR per trade limit (max_bpr_pct of total budget)
            max_allowed_bpr = self.total_budget * self.max_bpr_pct
            if bpr > max_allowed_bpr:
                logger.warning(f"[{self.name}] Alert rejected: BPR ${bpr} exceeds max allowed per trade (${max_allowed_bpr}).")
                continue

            # 🧮 CHERRY-PICK RANKING ALGORITHM
            # Return on Margin (ROM) = Premium / BPR
            base_rom = premium / bpr if bpr > 0 else Decimal('0.0')
            
            # Retrieve the self-learned rating factor multiplier for this strategy type
            multiplier = self.strategy_multipliers.get(strategy, Decimal('1.0000'))
            cherry_pick_score = base_rom * multiplier

            qualified_trades.append({
                "alert": alert,
                "calculated_rom": float(base_rom),
                "cherry_pick_score": float(cherry_pick_score),
                "portfolio_id": self.portfolio_id,
                "strategy_type": strategy,
                "ticker": ticker,
                "bpr": float(bpr),
                "premium": float(premium)
            })

        # Sort descending by cherry-pick score
        qualified_trades.sort(key=lambda x: x["cherry_pick_score"], reverse=True)
        return qualified_trades

    def route_and_log_selection(self, selection: Dict[str, Any]) -> Dict[str, Any]:
        """
        Atomically records trade selection inside DB tables based on Execution Mode.
        """
        trade_id = str(uuid.uuid4())
        portfolio_id = selection["portfolio_id"]
        strategy_type = selection["strategy_type"]
        ticker = selection["ticker"]
        bpr = selection["bpr"]
        premium = selection["premium"]
        score = selection["cherry_pick_score"]
        payload_str = json.dumps(selection["alert"])
        
        if self.execution_mode == "AUTOPILOT":
            status = "AUTO_PAPER_EXECUTED"
            # In AUTOPILOT, we automatically subtract from current strategy nav in strategy_capital_ledgers to simulate allocation
            self.engine_context.execute_async_write(
                "UPDATE strategy_capital_ledgers SET current_nav = current_nav - ? WHERE portfolio_id = ? AND strategy_type = ?;",
                str(bpr), portfolio_id, strategy_type
            )
        else:
            status = "PENDING_REVIEW"

        # Write to execution inbox table
        self.engine_context.execute_async_write(
            """
            INSERT INTO trade_execution_inbox 
            (trade_id, portfolio_id, strategy_type, ticker, buying_power_reduction, premium_collected, cherry_pick_score, execution_status, payload_json) 
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            trade_id, portfolio_id, strategy_type, ticker, str(bpr), str(premium), str(score), status, payload_str
        )
        
        return {
            "trade_id": trade_id,
            "portfolio_id": portfolio_id,
            "status": status,
            "score": score
        }
