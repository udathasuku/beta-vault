import json
import logging
from decimal import Decimal
from typing import Dict, Any, List
from quant_engine.core import engine_context
from quant_engine.agents.executive import fetch_live_sofr_rate

logger = logging.getLogger("quant_engine.services.mcp")

def mcp_json_rpc_gateway(request_str: str) -> str:
    """
    Main entry point for handling incoming MCP JSON-RPC messages 
    from the frontend terminal interface.
    """
    try:
        request = json.loads(request_str)
        method = request.get("method")
        params = request.get("params", {})
        request_id = request.get("id")
        
        if method == "get_all_portfolios_summary":
            result = handle_get_all_portfolios_summary()
        elif method == "get_betavault_telemetry":
            result = handle_get_betavault_telemetry(params)
        elif method == "save_portfolio_configuration":
            result = handle_save_portfolio_configuration(params)
        elif method == "create_portfolio":
            result = handle_create_portfolio(params)
        elif method == "create_new_portfolio":
            result = handle_create_new_portfolio(params)
        elif method == "evaluate_and_cherry_pick_alerts":
            result = handle_evaluate_and_cherry_pick_alerts(params)
        elif method == "get_execution_inbox":
            result = handle_get_execution_inbox(params)
        elif method == "get_closed_trades_log":
            result = handle_get_closed_trades_log(params)
        elif method == "execute_queued_trade":
            result = handle_execute_queued_trade(params)
        elif method == "resolve_simulated_trade":
            result = handle_resolve_simulated_trade(params)
        elif method == "inject_mock_alerts":
            result = handle_inject_mock_alerts(params)
        else:
            return json.dumps({
                "jsonrpc": "2.0",
                "error": {"code": -32601, "message": f"Method '{method}' not found"},
                "id": request_id
            })
            
        return json.dumps({
            "jsonrpc": "2.0",
            "result": result,
            "id": request_id
        })
        
    except Exception as e:
        logger.error(f"MCP Gateway execution failure: {str(e)}", exc_info=True)
        return json.dumps({
            "jsonrpc": "2.0",
            "error": {"code": -32603, "message": f"Internal JSON-RPC processing error: {str(e)}"},
            "id": None
        })

def handle_get_all_portfolios_summary() -> Dict[str, Any]:
    """
    [Gateway Endpoint] Aggregates cross-strategy sub-ledgers up to the parent 
    portfolio level to construct the multi-period landing directory view.
    """
    query = """
        SELECT 
            p.portfolio_id, 
            p.portfolio_name, 
            p.portfolio_type, 
            p.total_budget,
            p.execution_mode,
            COALESCE(SUM(s.current_nav), p.total_budget) as current_nav,
            COALESCE(SUM(s.current_nav - s.starting_capital), 0.0000) as total_gain_usd
        FROM portfolios p
        LEFT JOIN strategy_capital_ledgers s ON p.portfolio_id = s.portfolio_id
        GROUP BY p.portfolio_id;
    """
    records = engine_context.execute_ssd_read(query)
    
    portfolios_list = []
    for r in records:
        nav = Decimal(str(r['current_nav']))
        budget = Decimal(str(r['total_budget']))
        gain_usd = Decimal(str(r['total_gain_usd']))
        
        # Calculate percentages securely using precise Decimals
        gain_pct = (gain_usd / budget) * 100 if budget > 0 else Decimal('0.0000')
        
        portfolios_list.append({
            "portfolio_id": r['portfolio_id'],
            "portfolio_name": r['portfolio_name'],
            "portfolio_type": r['portfolio_type'],
            "total_budget": float(budget),
            "current_nav": float(nav),
            "total_gain_usd": float(gain_usd),
            "total_gain_pct": round(float(gain_pct), 2),
            "execution_mode": r.get('execution_mode', 'COPILOT')
        })
        
    system_status = "ACTIVE"
    try:
        status_rec = engine_context.execute_ssd_read(
            "SELECT key_value FROM betavault_system_state WHERE key_name = 'SYSTEM_STATUS';"
        )
        if status_rec:
            system_status = status_rec[0]['key_value']
    except Exception as e:
        logger.error(f"Failed to fetch SYSTEM_STATUS: {str(e)}")

    return {"status": "SUCCESS", "portfolios": portfolios_list, "system_status": system_status}

def handle_get_betavault_telemetry(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Gateway Endpoint] Extracts localized strategy buckets, time-series historical curves, 
    and global breaker states for a single target portfolio.
    """
    portfolio_id = params.get("portfolio_id")
    if not portfolio_id:
        return {"status": "ERROR", "message": "Missing required field: portfolio_id"}
        
    p_records = engine_context.execute_ssd_read(
        "SELECT * FROM portfolios WHERE portfolio_id = ?;",
        portfolio_id
    )
    if not p_records:
        return {"status": "ERROR", "message": f"Portfolio {portfolio_id} not found."}
    p = p_records[0]
        
    system_status = engine_context.execute_ssd_read(
        "SELECT key_value FROM betavault_system_state WHERE key_name = 'SYSTEM_STATUS'"
    )[0]['key_value']
    
    ledgers = engine_context.execute_ssd_read(
        "SELECT * FROM strategy_capital_ledgers WHERE portfolio_id = ?", 
        portfolio_id
    )
    
    # Compile trailing historical NAV vector for chart plotting
    timeseries = engine_context.execute_ssd_read(
        """
        SELECT sle.record_date, SUM(sle.eod_nav) as global_nav
        FROM strategy_ledger_entries sle
        JOIN strategy_capital_ledgers scl ON sle.strategy_id = scl.strategy_id
        WHERE scl.portfolio_id = ?
        GROUP BY sle.record_date
        ORDER BY sle.record_date ASC LIMIT 90;
        """,
        portfolio_id
    )
    
    ticker_records = engine_context.execute_ssd_read(
        "SELECT ticker_mode, allowed_tickers FROM portfolio_ticker_configs WHERE portfolio_id = ?;",
        portfolio_id
    )
    ticker_mode = "OPEN"
    allowed_tickers = ""
    if ticker_records:
        ticker_mode = ticker_records[0].get("ticker_mode", "OPEN")
        allowed_tickers = ticker_records[0].get("allowed_tickers", "")
    
    return {
        "status": "SUCCESS",
        "system_status": system_status,
        "sofr_rate": float(fetch_live_sofr_rate()),
        "portfolio_id": p["portfolio_id"],
        "portfolio_name": p["portfolio_name"],
        "portfolio_type": p["portfolio_type"],
        "total_budget": float(Decimal(str(p["total_budget"]))),
        "execution_mode": p.get("execution_mode", "COPILOT"),
        "max_bpr_per_trade_pct": float(Decimal(str(p.get("max_bpr_per_trade_pct", 0.15)))),
        "max_portfolio_beta": float(Decimal(str(p.get("max_portfolio_beta", 400.0)))),
        "ticker_mode": ticker_mode,
        "allowed_tickers": allowed_tickers,
        "ledgers": [
            {
                "strategy_id": l['strategy_id'],
                "strategy_type": l['strategy_type'],
                "starting_capital": float(l['starting_capital']),
                "current_nav": float(l['current_nav']),
                "high_water_mark": float(l['high_water_mark']),
                "volatility_reserve_pct": float(l['volatility_reserve_pct']),
                "performance_multiplier": float(Decimal(str(l.get('performance_multiplier', 1.0000))))
            } for l in ledgers
        ],
        "equity_curve": [
            {"date": t['record_date'], "nav": float(t['global_nav'])} for t in timeseries
        ]
    }

def handle_save_portfolio_configuration(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Gateway Endpoint] Persists allocation weights, margin boundaries, and ticker
    whitelists verified from the configuration frontpanel.
    """
    portfolio_id = params.get("portfolio_id")
    total_budget = params.get("total_budget")
    ticker_mode = params.get("ticker_mode", "OPEN")
    allowed_tickers = params.get("allowed_tickers", "")
    allowed_categories = params.get("allowed_categories", "")
    strategy_allocations = params.get("strategy_allocations", [])
    reserve_cash_pct = params.get("reserve_cash_pct", 10.0)
    
    execution_mode = params.get("execution_mode", "COPILOT")
    max_bpr_per_trade_pct = params.get("max_bpr_per_trade_pct", 0.15)
    max_portfolio_beta = params.get("max_portfolio_beta", 400.0)
    
    if not portfolio_id or total_budget is None:
        return {"status": "ERROR", "message": "Missing parameters: portfolio_id and total_budget are mandatory."}
        
    # Update portfolio budget and risk limits
    engine_context.execute_async_write(
        """
        UPDATE portfolios 
        SET total_budget = ?, execution_mode = ?, max_bpr_per_trade_pct = ?, max_portfolio_beta = ? 
        WHERE portfolio_id = ?;
        """,
        str(total_budget), execution_mode, str(max_bpr_per_trade_pct), str(max_portfolio_beta), portfolio_id
    )
    
    # Synchronize ticker filter restrictions
    engine_context.execute_async_write(
        """
        INSERT OR REPLACE INTO portfolio_ticker_configs 
        (portfolio_id, ticker_mode, allowed_tickers, allowed_categories) 
        VALUES (?, ?, ?, ?);
        """,
        portfolio_id, ticker_mode, allowed_tickers, allowed_categories
    )
    
    # Update strategy starting capital (budgets) based on weight allocations
    if strategy_allocations:
        non_reserve_budget = float(total_budget) * (1.0 - float(reserve_cash_pct) / 100.0)
        for alloc in strategy_allocations:
            stype = alloc.get("strategy_type")
            weight = float(alloc.get("weight", 0.0))
            starting_capital = non_reserve_budget * (weight / 100.0)
            
            existing = engine_context.execute_ssd_read(
                "SELECT strategy_id FROM strategy_capital_ledgers WHERE portfolio_id = ? AND strategy_type = ?;",
                portfolio_id, stype
            )
            
            if existing:
                strat_id = existing[0]["strategy_id"]
                engine_context.execute_async_write(
                    "UPDATE strategy_capital_ledgers SET starting_capital = ? WHERE strategy_id = ?;",
                    str(starting_capital), strat_id
                )
            elif starting_capital > 0:
                # If a strategy is newly enabled with non-zero weight, insert it!
                strat_id = f"strat-{portfolio_id[:8]}-{stype.lower()}"
                vol_reserve = 0.10
                if stype == "IRON_CONDOR":
                    vol_reserve = 0.20
                elif stype == "SHORT_STRANGLE":
                    vol_reserve = 0.25
                elif stype == "CALENDAR":
                    vol_reserve = 0.15
                    
                engine_context.execute_async_write(
                    """
                    INSERT INTO strategy_capital_ledgers 
                    (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark, volatility_reserve_pct) 
                    VALUES (?, ?, ?, ?, ?, ?, ?);
                    """,
                    strat_id, portfolio_id, stype, str(starting_capital), str(starting_capital), str(starting_capital), str(vol_reserve)
                )
    
    logger.info(f"[MCP] Boundaries and strategy weights updated successfully for portfolio {portfolio_id}")
    return {"status": "SUCCESS", "message": "Portfolio parameters securely committed."}

def handle_create_portfolio(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Gateway Endpoint] Dynamically instantiates a new parent portfolio 
    and automatically provisions default strategy ledgers.
    """
    import uuid
    portfolio_name = params.get("portfolio_name")
    portfolio_type = params.get("portfolio_type", "YIELD_GEN")
    total_budget = params.get("total_budget", 100000.0)
    ticker_mode = params.get("ticker_mode", "OPEN")
    allowed_tickers = params.get("allowed_tickers", "")
    allowed_categories = params.get("allowed_categories", "")
    
    execution_mode = params.get("execution_mode", "COPILOT")
    max_bpr_per_trade_pct = params.get("max_bpr_per_trade_pct", 0.15)
    max_portfolio_beta = params.get("max_portfolio_beta", 400.0)
    
    # Normalize portfolio_type in case human-readable names are supplied
    p_type_upper = str(portfolio_type).upper().replace(" ", "_")
    if "YIELD" in p_type_upper:
        portfolio_type = "YIELD_GEN"
    elif "GROWTH" in p_type_upper:
        portfolio_type = "GROWTH"
    elif "TAIL" in p_type_upper:
        portfolio_type = "TAIL_HEDGE"
    elif "WEATHER" in p_type_upper:
        portfolio_type = "ALL_WEATHER"
    
    if not portfolio_name:
        return {"status": "ERROR", "message": "portfolio_name is required"}
        
    portfolio_id = str(uuid.uuid4())
    
    # 1. Write Portfolios Entry
    engine_context.execute_async_write(
        """
        INSERT INTO portfolios 
        (portfolio_id, portfolio_name, portfolio_type, total_budget, execution_mode, max_bpr_per_trade_pct, max_portfolio_beta) 
        VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        portfolio_id, portfolio_name, portfolio_type, str(total_budget), execution_mode, str(max_bpr_per_trade_pct), str(max_portfolio_beta)
    )
    
    # 2. Write Ticker Configuration
    engine_context.execute_async_write(
        "INSERT INTO portfolio_ticker_configs (portfolio_id, ticker_mode, allowed_tickers, allowed_categories) VALUES (?, ?, ?, ?);",
        portfolio_id, ticker_mode, allowed_tickers, allowed_categories
    )
    
    # 3. Provision Default Strategies based on type
    strategies = []
    if portfolio_type == "YIELD_GEN":
        strategies = [
            ("IRON_CONDOR", total_budget * 0.4, total_budget * 0.4, total_budget * 0.4, 0.20),
            ("SHORT_STRANGLE", total_budget * 0.6, total_budget * 0.6, total_budget * 0.6, 0.25)
        ]
    elif portfolio_type == "GROWTH":
        strategies = [
            ("CALENDAR", total_budget, total_budget, total_budget, 0.10)
        ]
    elif portfolio_type == "TAIL_HEDGE":
        strategies = [
            ("CALENDAR", total_budget, total_budget, total_budget, 0.10)
        ]
    else: # ALL_WEATHER
        strategies = [
            ("IRON_CONDOR", total_budget * 0.5, total_budget * 0.5, total_budget * 0.5, 0.20),
            ("CALENDAR", total_budget * 0.5, total_budget * 0.5, total_budget * 0.5, 0.10)
        ]
        
    for idx, (stype, start, nav, hwm, res) in enumerate(strategies):
        strat_id = f"strat-{portfolio_id[:8]}-{idx}"
        engine_context.execute_async_write(
            "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark, volatility_reserve_pct) VALUES (?, ?, ?, ?, ?, ?, ?);",
            strat_id, portfolio_id, stype, str(start), str(nav), str(hwm), str(res)
        )
        
    logger.info(f"[MCP] Successfully created portfolio {portfolio_name} ({portfolio_id})")
    return {"status": "SUCCESS", "portfolio_id": portfolio_id}

def handle_create_new_portfolio(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Gateway Endpoint] Dynamically instantiates a new parent portfolio 
    and automatically provisions strategy ledgers based on allowed_strategies.
    """
    import uuid
    portfolio_name = params.get("portfolio_name")
    portfolio_type = params.get("portfolio_type", "YIELD_GEN")
    total_budget = params.get("total_budget")
    ticker_mode = params.get("ticker_mode", "OPEN")
    allowed_tickers = params.get("allowed_tickers", "")
    allowed_strategies = params.get("allowed_strategies", [])
    execution_mode = params.get("execution_mode", "COPILOT")
    max_bpr_pct = params.get("max_bpr_pct", 20.0)
    
    if not portfolio_name:
        return {"status": "ERROR", "message": "portfolio_name is required"}
    if total_budget is None:
        return {"status": "ERROR", "message": "total_budget is required"}
    if not allowed_strategies:
        return {"status": "ERROR", "message": "allowed_strategies cannot be empty"}
        
    portfolio_id = str(uuid.uuid4())
    
    # Force uppercase for tickers to prevent Alert Amnesia
    allowed_tickers = ",".join([t.strip().upper() for t in allowed_tickers.split(",") if t.strip()])
    
    budget_dec = Decimal(str(total_budget))
    max_bpr_pct_dec = Decimal(str(max_bpr_pct))
    max_bpr_per_trade_pct = max_bpr_pct_dec / Decimal("100.0")
    
    # Mathematical atomicity: precise Decimal division
    num_strats = len(allowed_strategies)
    starting_capital = budget_dec / Decimal(num_strats)
    
    try:
        with engine_context.db.begin() as conn:
            # 1. Insert parent portfolio
            conn.exec_driver_sql(
                """
                INSERT INTO portfolios 
                (portfolio_id, portfolio_name, portfolio_type, total_budget, execution_mode, max_bpr_per_trade_pct) 
                VALUES (?, ?, ?, ?, ?, ?);
                """,
                (portfolio_id, portfolio_name, portfolio_type, str(budget_dec), execution_mode, str(max_bpr_per_trade_pct))
            )
            
            # 2. Insert ticker configurations
            conn.exec_driver_sql(
                """
                INSERT INTO portfolio_ticker_configs 
                (portfolio_id, ticker_mode, allowed_tickers, allowed_categories) 
                VALUES (?, ?, ?, ?);
                """,
                (portfolio_id, ticker_mode, allowed_tickers, "")
            )
            
            # 3. Insert strategy ledgers dynamically
            for stype in allowed_strategies:
                strat_id = f"strat-{portfolio_id[:8]}-{stype.lower().replace('_', '-')}"
                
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
                    (strat_id, portfolio_id, stype, str(starting_capital), str(starting_capital), str(starting_capital), str(vol_reserve), "1.0000")
                )
                
        logger.info(f"[MCP] Successfully created new custom portfolio {portfolio_name} ({portfolio_id}) with {num_strats} strategies.")
        return {"status": "SUCCESS", "portfolio_id": portfolio_id}
    except Exception as e:
        logger.error(f"Failed to create new custom portfolio: {str(e)}")
        return {"status": "ERROR", "message": f"Database transaction failed: {str(e)}"}

# --- Fund-of-Funds Relational Gateway Handlers ---

def handle_evaluate_and_cherry_pick_alerts(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Gateway Endpoint] Triggers the Portfolio Manager sub-agent to scan global alerts,
    filter for compliance, score by ROM, and route them to the execution inbox or active ledgers.
    """
    portfolio_id = params.get("portfolio_id")
    alerts = params.get("alerts", [])
    if not portfolio_id:
        return {"status": "ERROR", "message": "portfolio_id is required"}
        
    from quant_engine.agents.portfolio_manager import PortfolioManagerAgent
    agent = PortfolioManagerAgent(portfolio_id, engine_context)
    qualified = agent.evaluate_and_cherry_pick(alerts)
    
    results = []
    for trade in qualified:
        res = agent.route_and_log_selection(trade)
        results.append(res)
        
    return {
        "status": "SUCCESS",
        "results": results
    }

def handle_get_execution_inbox(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Gateway Endpoint] Retrieves the active execution inbox (both pending and auto-executed items)
    for a given portfolio.
    """
    portfolio_id = params.get("portfolio_id")
    if not portfolio_id:
        return {"status": "ERROR", "message": "portfolio_id is required"}
        
    query = """
        SELECT trade_id, portfolio_id, strategy_type, ticker, buying_power_reduction, premium_collected, cherry_pick_score, execution_status, payload_json, created_at
        FROM trade_execution_inbox
        WHERE portfolio_id = ?
        ORDER BY created_at DESC;
    """
    records = engine_context.execute_ssd_read(query, portfolio_id)
    return {
        "status": "SUCCESS",
        "inbox": [
            {
                "trade_id": r["trade_id"],
                "portfolio_id": r["portfolio_id"],
                "strategy_type": r["strategy_type"],
                "ticker": r["ticker"],
                "buying_power_reduction": float(Decimal(str(r["buying_power_reduction"]))),
                "premium_collected": float(Decimal(str(r["premium_collected"]))),
                "cherry_pick_score": float(Decimal(str(r["cherry_pick_score"]))),
                "execution_status": r["execution_status"],
                "payload_json": json.loads(r["payload_json"]) if r["payload_json"] else {},
                "created_at": r["created_at"]
            } for r in records
        ]
    }

def handle_get_closed_trades_log(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Gateway Endpoint] Retrieves the finalized closed trades log for reinforcement learning verification.
    """
    portfolio_id = params.get("portfolio_id")
    if not portfolio_id:
        return {"status": "ERROR", "message": "portfolio_id is required"}
        
    query = """
        SELECT trade_id, portfolio_id, strategy_type, ticker, realized_pnl, is_win, closed_at
        FROM closed_trades_log
        WHERE portfolio_id = ?
        ORDER BY closed_at DESC;
    """
    records = engine_context.execute_ssd_read(query, portfolio_id)
    return {
        "status": "SUCCESS",
        "closed_trades": [
            {
                "trade_id": r["trade_id"],
                "portfolio_id": r["portfolio_id"],
                "strategy_type": r["strategy_type"],
                "ticker": r["ticker"],
                "realized_pnl": float(Decimal(str(r["realized_pnl"]))),
                "is_win": int(r["is_win"]),
                "closed_at": r["closed_at"]
            } for r in records
        ]
    }

def handle_execute_queued_trade(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Gateway Endpoint] Manually confirms and executes a trade from the COPILOT inbox, deducting buying power.
    """
    trade_id = params.get("trade_id")
    if not trade_id:
        return {"status": "ERROR", "message": "trade_id is required"}
        
    records = engine_context.execute_ssd_read(
        "SELECT portfolio_id, strategy_type, buying_power_reduction, execution_status FROM trade_execution_inbox WHERE trade_id = ?;",
        trade_id
    )
    if not records:
        return {"status": "ERROR", "message": f"Trade ID {trade_id} not found."}
        
    r = records[0]
    if r["execution_status"] != "PENDING_REVIEW":
        return {"status": "ERROR", "message": f"Trade {trade_id} is already in state {r['execution_status']}."}
        
    portfolio_id = r["portfolio_id"]
    strategy_type = r["strategy_type"]
    bpr = Decimal(str(r["buying_power_reduction"]))
    
    # Deduct BPR from the corresponding strategy's NAV
    engine_context.execute_async_write(
        "UPDATE strategy_capital_ledgers SET current_nav = current_nav - ? WHERE portfolio_id = ? AND strategy_type = ?;",
        str(bpr), portfolio_id, strategy_type
    )
    
    # Update the status to EXECUTED
    engine_context.execute_async_write(
        "UPDATE trade_execution_inbox SET execution_status = 'EXECUTED' WHERE trade_id = ?;",
        trade_id
    )
    
    logger.info(f"[MCP] Manually executed trade {trade_id} (Deducted ${bpr} margin).")
    return {"status": "SUCCESS", "message": "Trade successfully executed."}

def handle_resolve_simulated_trade(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Gateway Endpoint] Simulates closing a position, updating strategy NAV, logging closed trades,
    and running the reinforcement learning multiplier updates bounded between 0.20 and 3.00.
    """
    trade_id = params.get("trade_id")
    outcome = params.get("outcome")  # "WIN" or "LOSS"
    if not trade_id or not outcome:
        return {"status": "ERROR", "message": "trade_id and outcome are required"}
        
    outcome_upper = outcome.upper()
    if outcome_upper not in ("WIN", "LOSS"):
        return {"status": "ERROR", "message": "outcome must be 'WIN' or 'LOSS'"}
        
    records = engine_context.execute_ssd_read(
        "SELECT portfolio_id, strategy_type, ticker, buying_power_reduction FROM trade_execution_inbox WHERE trade_id = ?;",
        trade_id
    )
    if not records:
        return {"status": "ERROR", "message": f"Trade ID {trade_id} not found."}
        
    r = records[0]
    portfolio_id = r["portfolio_id"]
    strategy_type = r["strategy_type"]
    ticker = r["ticker"]
    bpr = Decimal(str(r["buying_power_reduction"]))
    
    # Calculate returns: Win = +50% of BPR; Loss = -100% of BPR
    if outcome_upper == "WIN":
        realized_pnl = bpr * Decimal("0.50")
        is_win = 1
        multiplier_step = Decimal("0.05")
    else:
        realized_pnl = -bpr
        is_win = 0
        multiplier_step = Decimal("-0.05")
        
    # Return of collateral (BPR) + realized gain/loss
    nav_return = bpr + realized_pnl
    
    # Retrieve current NAV and high water mark to update them
    ledger_records = engine_context.execute_ssd_read(
        "SELECT current_nav, high_water_mark FROM strategy_capital_ledgers WHERE portfolio_id = ? AND strategy_type = ?;",
        portfolio_id, strategy_type
    )
    if ledger_records:
        current_nav = Decimal(str(ledger_records[0]["current_nav"]))
        high_water_mark = Decimal(str(ledger_records[0]["high_water_mark"]))
        new_nav = current_nav + nav_return
        new_hwm = max(high_water_mark, new_nav)
        
        engine_context.execute_async_write(
            "UPDATE strategy_capital_ledgers SET current_nav = ?, high_water_mark = ? WHERE portfolio_id = ? AND strategy_type = ?;",
            str(new_nav), str(new_hwm), portfolio_id, strategy_type
        )
        
    # Update strategy performance multiplier with strict boundaries [0.20, 3.00]
    engine_context.execute_async_write(
        """
        UPDATE strategy_capital_ledgers 
        SET performance_multiplier = MIN(3.00, MAX(0.20, performance_multiplier + ?)) 
        WHERE portfolio_id = ? AND strategy_type = ?;
        """,
        str(multiplier_step), portfolio_id, strategy_type
    )
    
    # Insert closed trade log
    engine_context.execute_async_write(
        """
        INSERT INTO closed_trades_log (trade_id, portfolio_id, strategy_type, ticker, realized_pnl, is_win)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        trade_id, portfolio_id, strategy_type, ticker, str(realized_pnl), is_win
    )
    
    # Clean up from the inbox
    engine_context.execute_async_write(
        "DELETE FROM trade_execution_inbox WHERE trade_id = ?;",
        trade_id
    )
    
    logger.info(f"[MCP] Closed trade {trade_id} as {outcome_upper}. PnL: ${realized_pnl}. Multiplier stepped.")
    return {
        "status": "SUCCESS",
        "message": f"Trade resolved as {outcome_upper}. PnL: {float(realized_pnl)}."
    }

def handle_inject_mock_alerts(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    [Developer Utility] Instantly feeds 5 mock options alerts to test the PortfolioManagerAgent.
    """
    portfolio_id = params.get("portfolio_id")
    if not portfolio_id:
        return {"status": "ERROR", "message": "portfolio_id is required"}
        
    mock_alerts = [
        {
            "ticker": "AAPL",
            "strategy": "IRON_CONDOR",
            "metrics": {
                "buying_power_reduction": 2000.0,
                "net_credit": 400.0
            },
            "timestamp": "2026-06-20T20:00:00Z"
        },
        {
            "ticker": "NVDA",
            "strategy": "SHORT_STRANGLE",
            "metrics": {
                "buying_power_reduction": 5000.0,
                "net_credit": 1500.0
            },
            "timestamp": "2026-06-20T20:00:00Z"
        },
        {
            "ticker": "MSFT",
            "strategy": "CALENDAR",
            "metrics": {
                "buying_power_reduction": 1000.0,
                "net_credit": 150.0
            },
            "timestamp": "2026-06-20T20:00:00Z"
        },
        # High BPR condor to test max BPR filtering
        {
            "ticker": "GOOGL",
            "strategy": "IRON_CONDOR",
            "metrics": {
                "buying_power_reduction": 80000.0,
                "net_credit": 16000.0
            },
            "timestamp": "2026-06-20T20:00:00Z"
        },
        # Low BPR calendar
        {
            "ticker": "AAPL",
            "strategy": "CALENDAR",
            "metrics": {
                "buying_power_reduction": 500.0,
                "net_credit": 50.0
            },
            "timestamp": "2026-06-20T20:00:00Z"
        }
    ]
    
    from quant_engine.agents.portfolio_manager import PortfolioManagerAgent
    agent = PortfolioManagerAgent(portfolio_id, engine_context)
    qualified = agent.evaluate_and_cherry_pick(mock_alerts)
    
    results = []
    for trade in qualified:
        res = agent.route_and_log_selection(trade)
        results.append(res)
        
    return {
        "status": "SUCCESS",
        "message": f"Injected {len(mock_alerts)} mock alerts. Qualified & routed {len(qualified)}.",
        "results": results
    }

