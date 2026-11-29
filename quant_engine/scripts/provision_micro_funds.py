import uuid
import logging
from decimal import Decimal
from quant_engine.core import engine_context, init_sqlite_db

# Configure logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("quant_engine.scripts.provision_micro_funds")

TICKERS = ["SPX", "QQQ", "SPY", "META", "MSFT", "AMZN", "NVDA", "MU", "TSLA"]
BUDGET = Decimal("10000.0000")
STRATEGIES = ["IRON_CONDOR", "SHORT_PUT", "JADE_LIZARD", "ZEBRA", "RATIO_SPREAD"]
STRAT_CAPITAL = BUDGET / Decimal(len(STRATEGIES)) # $2,000.0000

def provision_micro_funds():
    logger.info("Initializing BetaVault Single-Asset Micro-Funds database provisioning...")
    
    try:
        # Enforce table initialization first
        init_sqlite_db()
        
        # Wrap everything in a single database transaction for atomicity
        with engine_context.db.begin() as conn:
            logger.info("Purging all existing database data (dummy portfolios, active alerts, logs)...")
            # 1. Clean up existing data to be ready for execution
            conn.exec_driver_sql("DELETE FROM closed_trades_log;")
            conn.exec_driver_sql("DELETE FROM trade_execution_inbox;")
            conn.exec_driver_sql("DELETE FROM strategy_ledger_entries;")
            conn.exec_driver_sql("DELETE FROM strategy_capital_ledgers;")
            conn.exec_driver_sql("DELETE FROM portfolio_ticker_configs;")
            conn.exec_driver_sql("DELETE FROM portfolios;")
            conn.exec_driver_sql("UPDATE betavault_system_state SET key_value = 'ACTIVE' WHERE key_name = 'SYSTEM_STATUS';")
            
            logger.info("Inserting 9 new single-ticker micro-funds...")
            for ticker in TICKERS:
                portfolio_id = str(uuid.uuid4())
                portfolio_name = f"{ticker} Micro-Fund"
                
                # 2. Insert into portfolios table
                conn.exec_driver_sql(
                    """
                    INSERT INTO portfolios 
                    (portfolio_id, portfolio_name, portfolio_type, total_budget, execution_mode, max_bpr_per_trade_pct) 
                    VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (portfolio_id, portfolio_name, "YIELD_GEN", str(BUDGET), "AUTOPILOT", "0.2000")
                )
                
                # 3. Insert into portfolio_ticker_configs table
                conn.exec_driver_sql(
                    """
                    INSERT INTO portfolio_ticker_configs 
                    (portfolio_id, ticker_mode, allowed_tickers, allowed_categories) 
                    VALUES (?, ?, ?, ?);
                    """,
                    (portfolio_id, "SPECIFIC", ticker, "")
                )
                
                # 4. Insert 5 strategies into strategy_capital_ledgers
                for stype in STRATEGIES:
                    strat_id = f"strat-{portfolio_id[:8]}-{stype.lower().replace('_', '-')}"
                    
                    # Set strategy-specific volatility reserve pct
                    vol_reserve = Decimal("0.1000")
                    if stype == "IRON_CONDOR":
                        vol_reserve = Decimal("0.2000")
                    elif stype == "SHORT_PUT":
                        vol_reserve = Decimal("0.2500")
                    elif stype == "CALENDAR":
                        vol_reserve = Decimal("0.1500")
                        
                    conn.exec_driver_sql(
                        """
                        INSERT INTO strategy_capital_ledgers 
                        (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark, volatility_reserve_pct, performance_multiplier) 
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (strat_id, portfolio_id, stype, str(STRAT_CAPITAL), str(STRAT_CAPITAL), str(STRAT_CAPITAL), str(vol_reserve), "1.0000")
                    )
                logger.info(f"Successfully provisioned desk: {portfolio_name} ({portfolio_id[:8]})")
                
        logger.info("Database transaction committed successfully. All desks ready.")
    except Exception as e:
        logger.error(f"Error provisioning desks: {str(e)}")
        raise e

if __name__ == "__main__":
    provision_micro_funds()
