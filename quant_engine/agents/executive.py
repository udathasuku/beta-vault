import logging
from decimal import Decimal
from typing import Dict, Any

logger = logging.getLogger("quant_engine.betavault")

def fetch_live_sofr_rate() -> Decimal:
    """Brihaspati Role: Fetches live daily SOFR. Currently mocked for MVP execution."""
    return Decimal('0.0363')

def check_systemic_breaker(engine_context) -> bool:
    """
    [BRIHASPATI] Monitors aggregate portfolio drawdown. 
    Triggers a systemic halt if global drawdown hits 15%.
    """
    status = engine_context.execute_ssd_read("SELECT key_value FROM betavault_system_state WHERE key_name = 'SYSTEM_STATUS'")
    if status and status[0]['key_value'] == 'HALTED_SYSTEMIC_DRAWDOWN':
        return True
        
    ledgers = engine_context.execute_ssd_read("SELECT current_nav, high_water_mark FROM strategy_capital_ledgers")
    if not ledgers:
        return False
        
    global_nav = sum(Decimal(str(r['current_nav'])) for r in ledgers)
    global_hwm = sum(Decimal(str(r['high_water_mark'])) for r in ledgers)
    
    if global_hwm > Decimal('0'):
        drawdown = (global_hwm - global_nav) / global_hwm
        if drawdown >= Decimal('0.15'):
            logger.critical("[BRIHASPATI] SYSTEMIC 15% DRAWDOWN BREAKER TRIGGERED. HALTING NEW ENTRIES.")
            engine_context.execute_async_write(
                "UPDATE betavault_system_state SET key_value = 'HALTED_SYSTEMIC_DRAWDOWN' WHERE key_name = 'SYSTEM_STATUS'"
            )
            return True
    return False

def validate_ticker_eligibility(ticker: str, portfolio_id: str, engine_context) -> bool:
    """
    [KUBERA] Validates if a generated alert's ticker is permitted inside the target portfolio.
    """
    config = engine_context.execute_ssd_read(
        "SELECT ticker_mode, allowed_tickers FROM portfolio_ticker_configs WHERE portfolio_id = ?",
        portfolio_id
    )
    if not config:
        return True  # Open by default if no config exists
        
    mode = config[0].get('ticker_mode', 'OPEN')
    if mode == 'OPEN':
        return True
    elif mode == 'SPECIFIC':
        allowed = config[0].get('allowed_tickers', '')
        if not allowed or ticker.upper() not in [t.strip().upper() for t in allowed.split(',')]:
            logger.warning(f"[KUBERA] Ticker {ticker} rejected. Not in specific whitelist for portfolio {portfolio_id}.")
            return False
            
    # CATEGORIES mode can be mapped here using a static dictionary or broker API.
    return True

def calculate_kubera_allocation(strategy_type: str, portfolio_id: str, engine_context) -> Decimal:
    """
    [KUBERA] Computes exact deployable Buying Power Reduction (BPR) 
    factoring in the safety volatility reserve percentage.
    """
    record = engine_context.execute_ssd_read(
        "SELECT current_nav, volatility_reserve_pct FROM strategy_capital_ledgers WHERE strategy_type = ? AND portfolio_id = ? LIMIT 1",
        strategy_type, portfolio_id
    )
    if not record:
        return Decimal('0.0000')
        
    nav = Decimal(str(record[0]['current_nav']))
    reserve = Decimal(str(record[0]['volatility_reserve_pct']))
    
    # Capital Deployable = NAV - (NAV * Reserve)
    return nav * (Decimal('1.0') - reserve)

def execute_daily_mtm_settlement(engine_context):
    """
    [CHITRAGUPTA] Runs post-market to snapshot historical NAV, update HWMs, 
    and calculate daily returns for timeseries equity curves.
    """
    logger.info("[CHITRAGUPTA] Initiating daily Mark-to-Market settlement.")
    # In a live environment, this function pulls the realized/unrealized P/L from the broker
    # and updates `current_nav`, checks `high_water_mark`, and inserts into `strategy_ledger_entries`.
    pass
