import os
import pytest
import json
from decimal import Decimal
from quant_engine.core import (
    engine,
    engine_context,
    init_sqlite_db,
    DB_PATH
)
from quant_engine.agents.portfolio_manager import PortfolioManagerAgent
from quant_engine.services.mcp_portfolio_governance import (
    handle_evaluate_and_cherry_pick_alerts,
    handle_get_execution_inbox,
    handle_get_closed_trades_log,
    handle_execute_queued_trade,
    handle_resolve_simulated_trade,
    handle_inject_mock_alerts,
    handle_create_new_portfolio
)

@pytest.fixture(scope="function", autouse=True)
def setup_teardown_db():
    assert "test" in DB_PATH, f"Expected test database path, got {DB_PATH}"
    
    engine.dispose()
    for suffix in ["", "-wal", "-shm"]:
        file_path = f"{DB_PATH}{suffix}"
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass

    init_sqlite_db()
    
    # Clear seed data for absolute test isolation
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM closed_trades_log;")
        conn.exec_driver_sql("DELETE FROM trade_execution_inbox;")
        conn.exec_driver_sql("DELETE FROM strategy_ledger_entries;")
        conn.exec_driver_sql("DELETE FROM strategy_capital_ledgers;")
        conn.exec_driver_sql("DELETE FROM portfolio_ticker_configs;")
        conn.exec_driver_sql("DELETE FROM portfolios;")
        conn.exec_driver_sql("UPDATE betavault_system_state SET key_value = 'ACTIVE' WHERE key_name = 'SYSTEM_STATUS';")
    
    yield
    
    engine.dispose()
    for suffix in ["", "-wal", "-shm"]:
        file_path = f"{DB_PATH}{suffix}"
        if os.path.exists(file_path):
            try:
                os.remove(file_path)
            except OSError:
                pass

def test_portfolio_manager_mandate_filtering():
    # Setup portfolio: total budget $100,000, max BPR 10% ($10,000)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget, execution_mode, max_bpr_per_trade_pct) "
            "VALUES ('p-test', 'Test Desk', 'YIELD_GEN', 100000.0, 'COPILOT', 0.10);"
        )
        conn.exec_driver_sql(
            "INSERT INTO portfolio_ticker_configs (portfolio_id, ticker_mode, allowed_tickers) "
            "VALUES ('p-test', 'SPECIFIC', 'AAPL,MSFT');"
        )
        conn.exec_driver_sql(
            "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark, performance_multiplier) "
            "VALUES ('s-test-ic', 'p-test', 'IRON_CONDOR', 50000.0, 50000.0, 50000.0, 1.2);"
        )

    agent = PortfolioManagerAgent("p-test", engine_context)
    
    alerts = [
        # Qualified
        {
            "ticker": "AAPL",
            "strategy": "IRON_CONDOR",
            "metrics": {"buying_power_reduction": 5000.0, "net_credit": 1000.0}
        },
        # Rejected: Ticker not in whitelist
        {
            "ticker": "TSLA",
            "strategy": "IRON_CONDOR",
            "metrics": {"buying_power_reduction": 5000.0, "net_credit": 1000.0}
        },
        # Rejected: Strategy not allowed
        {
            "ticker": "AAPL",
            "strategy": "SHORT_STRANGLE",
            "metrics": {"buying_power_reduction": 5000.0, "net_credit": 1000.0}
        },
        # Rejected: BPR exceeds max allowed per trade (10% of 100,000 = 10,000)
        {
            "ticker": "AAPL",
            "strategy": "IRON_CONDOR",
            "metrics": {"buying_power_reduction": 15000.0, "net_credit": 3000.0}
        }
    ]

    qualified = agent.evaluate_and_cherry_pick(alerts)
    assert len(qualified) == 1
    q = qualified[0]
    assert q["ticker"] == "AAPL"
    assert q["strategy_type"] == "IRON_CONDOR"
    assert q["calculated_rom"] == 0.20
    # Cherry pick score = ROM * multiplier = 0.20 * 1.2 = 0.24
    assert round(q["cherry_pick_score"], 4) == 0.24

def test_copilot_versus_autopilot_routing():
    # Setup database with one Copilot portfolio and one Autopilot portfolio
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget, execution_mode, max_bpr_per_trade_pct) "
            "VALUES ('p-copilot', 'Copilot Desk', 'YIELD_GEN', 100000.0, 'COPILOT', 0.15);"
        )
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget, execution_mode, max_bpr_per_trade_pct) "
            "VALUES ('p-autopilot', 'Autopilot Desk', 'YIELD_GEN', 100000.0, 'AUTOPILOT', 0.15);"
        )
        for pid in ('p-copilot', 'p-autopilot'):
            conn.exec_driver_sql(
                f"INSERT INTO portfolio_ticker_configs (portfolio_id, ticker_mode, allowed_tickers) "
                f"VALUES ('{pid}', 'OPEN', '');"
            )
            conn.exec_driver_sql(
                f"INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark) "
                f"VALUES ('s-{pid}-ic', '{pid}', 'IRON_CONDOR', 50000.0, 50000.0, 50000.0);"
            )

    alert = {
        "ticker": "NVDA",
        "strategy": "IRON_CONDOR",
        "metrics": {"buying_power_reduction": 10000.0, "net_credit": 2000.0}
    }

    # 1. Copilot evaluation
    agent_copilot = PortfolioManagerAgent("p-copilot", engine_context)
    qualified_copilot = agent_copilot.evaluate_and_cherry_pick([alert])
    assert len(qualified_copilot) == 1
    res_copilot = agent_copilot.route_and_log_selection(qualified_copilot[0])
    assert res_copilot["status"] == "PENDING_REVIEW"
    
    # Check current NAV is unchanged
    nav_cop = engine_context.execute_ssd_read("SELECT current_nav FROM strategy_capital_ledgers WHERE strategy_id = 's-p-copilot-ic';")[0]["current_nav"]
    assert float(nav_cop) == 50000.0

    # 2. Autopilot evaluation
    agent_autopilot = PortfolioManagerAgent("p-autopilot", engine_context)
    qualified_autopilot = agent_autopilot.evaluate_and_cherry_pick([alert])
    assert len(qualified_autopilot) == 1
    res_autopilot = agent_autopilot.route_and_log_selection(qualified_autopilot[0])
    assert res_autopilot["status"] == "AUTO_PAPER_EXECUTED"
    
    # Check current NAV has subtracted the BPR (50000 - 10000 = 40000)
    nav_auto = engine_context.execute_ssd_read("SELECT current_nav FROM strategy_capital_ledgers WHERE strategy_id = 's-p-autopilot-ic';")[0]["current_nav"]
    assert float(nav_auto) == 40000.0

def test_gateway_rpc_workflow_and_learning_clamp():
    # Setup portfolio and ledger
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget, execution_mode, max_bpr_per_trade_pct) "
            "VALUES ('p-gate', 'Gateway Test', 'YIELD_GEN', 100000.0, 'COPILOT', 0.15);"
        )
        conn.exec_driver_sql(
            "INSERT INTO portfolio_ticker_configs (portfolio_id, ticker_mode, allowed_tickers) "
            "VALUES ('p-gate', 'OPEN', '');"
        )
        conn.exec_driver_sql(
            "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark, performance_multiplier) "
            "VALUES ('s-gate-ic', 'p-gate', 'IRON_CONDOR', 50000.0, 50000.0, 50000.0, 1.0);"
        )

    alerts = [
        {
            "ticker": "AAPL",
            "strategy": "IRON_CONDOR",
            "metrics": {"buying_power_reduction": 10000.0, "net_credit": 2000.0}
        }
    ]

    # Evaluate & cherry pick
    eval_res = handle_evaluate_and_cherry_pick_alerts({"portfolio_id": "p-gate", "alerts": alerts})
    assert eval_res["status"] == "SUCCESS"
    assert len(eval_res["results"]) == 1
    trade_id = eval_res["results"][0]["trade_id"]

    # Verify trade is in execution inbox
    inbox_res = handle_get_execution_inbox({"portfolio_id": "p-gate"})
    assert inbox_res["status"] == "SUCCESS"
    assert len(inbox_res["inbox"]) == 1
    assert inbox_res["inbox"][0]["trade_id"] == trade_id
    assert inbox_res["inbox"][0]["execution_status"] == "PENDING_REVIEW"

    # Manually execute trade from inbox
    exec_res = handle_execute_queued_trade({"trade_id": trade_id})
    assert exec_res["status"] == "SUCCESS"

    # Verify status changed and current NAV is updated
    inbox_res2 = handle_get_execution_inbox({"portfolio_id": "p-gate"})
    assert inbox_res2["inbox"][0]["execution_status"] == "EXECUTED"
    
    nav = engine_context.execute_ssd_read("SELECT current_nav FROM strategy_capital_ledgers WHERE strategy_id = 's-gate-ic';")[0]["current_nav"]
    assert float(nav) == 40000.0  # 50000 - 10000 BPR

    # Resolve trade as WIN (outcome="WIN", should add 5% step to multiplier: 1.0 -> 1.05)
    win_res = handle_resolve_simulated_trade({"trade_id": trade_id, "outcome": "WIN"})
    assert win_res["status"] == "SUCCESS"

    # Verify multiplier increased to 1.05
    mult = engine_context.execute_ssd_read("SELECT performance_multiplier FROM strategy_capital_ledgers WHERE strategy_id = 's-gate-ic';")[0]["performance_multiplier"]
    assert round(float(mult), 2) == 1.05

    # Verify NAV is updated with return of BPR + realized_pnl (+50% of BPR = 5000). NAV should be 40000 + 10000 + 5000 = 55000
    nav2 = engine_context.execute_ssd_read("SELECT current_nav FROM strategy_capital_ledgers WHERE strategy_id = 's-gate-ic';")[0]["current_nav"]
    assert float(nav2) == 55000.0

    # Verify trade is moved to closed_trades_log and deleted from inbox
    closed_res = handle_get_closed_trades_log({"portfolio_id": "p-gate"})
    assert len(closed_res["closed_trades"]) == 1
    assert closed_res["closed_trades"][0]["trade_id"] == trade_id
    assert closed_res["closed_trades"][0]["realized_pnl"] == 5000.0
    assert closed_res["closed_trades"][0]["is_win"] == 1

    inbox_res3 = handle_get_execution_inbox({"portfolio_id": "p-gate"})
    assert len(inbox_res3["inbox"]) == 0

    # Test clamping on consecutive losses
    # Set performance_multiplier to 0.25
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE strategy_capital_ledgers SET performance_multiplier = 0.25 WHERE strategy_id = 's-gate-ic';")
        # Insert a mock trade in the inbox that was EXECUTED
        conn.exec_driver_sql(
            "INSERT INTO trade_execution_inbox (trade_id, portfolio_id, strategy_type, ticker, buying_power_reduction, premium_collected, cherry_pick_score, execution_status, payload_json) "
            "VALUES ('trade-loss-clamp', 'p-gate', 'IRON_CONDOR', 'AAPL', 10000.0, 2000.0, 0.2, 'EXECUTED', '{}');"
        )
    
    # Resolve as LOSS. Step is -0.05. Multiplier goes from 0.25 -> 0.20
    loss_res = handle_resolve_simulated_trade({"trade_id": "trade-loss-clamp", "outcome": "LOSS"})
    assert loss_res["status"] == "SUCCESS"
    mult_loss = engine_context.execute_ssd_read("SELECT performance_multiplier FROM strategy_capital_ledgers WHERE strategy_id = 's-gate-ic';")[0]["performance_multiplier"]
    assert round(float(mult_loss), 2) == 0.20

    # Insert another trade to loss clamp
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO trade_execution_inbox (trade_id, portfolio_id, strategy_type, ticker, buying_power_reduction, premium_collected, cherry_pick_score, execution_status, payload_json) "
            "VALUES ('trade-loss-clamp-2', 'p-gate', 'IRON_CONDOR', 'AAPL', 10000.0, 2000.0, 0.2, 'EXECUTED', '{}');"
        )
    # Resolve as LOSS. Multiplier would go 0.20 -> 0.15, but should be clamped to 0.20 floor!
    loss_res2 = handle_resolve_simulated_trade({"trade_id": "trade-loss-clamp-2", "outcome": "LOSS"})
    assert loss_res2["status"] == "SUCCESS"
    mult_loss2 = engine_context.execute_ssd_read("SELECT performance_multiplier FROM strategy_capital_ledgers WHERE strategy_id = 's-gate-ic';")[0]["performance_multiplier"]
    assert round(float(mult_loss2), 2) == 0.20  # Clamped!

    # Test clamping on consecutive wins
    # Set performance_multiplier to 2.95
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE strategy_capital_ledgers SET performance_multiplier = 2.95 WHERE strategy_id = 's-gate-ic';")
        conn.exec_driver_sql(
            "INSERT INTO trade_execution_inbox (trade_id, portfolio_id, strategy_type, ticker, buying_power_reduction, premium_collected, cherry_pick_score, execution_status, payload_json) "
            "VALUES ('trade-win-clamp-1', 'p-gate', 'IRON_CONDOR', 'AAPL', 10000.0, 2000.0, 0.2, 'EXECUTED', '{}');"
        )
    
    # Resolve as WIN. Multiplier goes from 2.95 -> 3.00
    win_res_clamp1 = handle_resolve_simulated_trade({"trade_id": "trade-win-clamp-1", "outcome": "WIN"})
    assert win_res_clamp1["status"] == "SUCCESS"
    mult_win = engine_context.execute_ssd_read("SELECT performance_multiplier FROM strategy_capital_ledgers WHERE strategy_id = 's-gate-ic';")[0]["performance_multiplier"]
    assert round(float(mult_win), 2) == 3.00

    # Insert another trade to win clamp
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO trade_execution_inbox (trade_id, portfolio_id, strategy_type, ticker, buying_power_reduction, premium_collected, cherry_pick_score, execution_status, payload_json) "
            "VALUES ('trade-win-clamp-2', 'p-gate', 'IRON_CONDOR', 'AAPL', 10000.0, 2000.0, 0.2, 'EXECUTED', '{}');"
        )
    # Resolve as WIN. Multiplier would go 3.00 -> 3.05, but should be clamped to 3.00 ceiling!
    win_res_clamp2 = handle_resolve_simulated_trade({"trade_id": "trade-win-clamp-2", "outcome": "WIN"})
    assert win_res_clamp2["status"] == "SUCCESS"
    mult_win2 = engine_context.execute_ssd_read("SELECT performance_multiplier FROM strategy_capital_ledgers WHERE strategy_id = 's-gate-ic';")[0]["performance_multiplier"]
    assert round(float(mult_win2), 2) == 3.00  # Clamped!

def test_inject_mock_alerts():
    # Setup database
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO portfolios (portfolio_id, portfolio_name, portfolio_type, total_budget, execution_mode, max_bpr_per_trade_pct) "
            "VALUES ('p-mock', 'Mock Test', 'YIELD_GEN', 100000.0, 'COPILOT', 0.15);"
        )
        conn.exec_driver_sql(
            "INSERT INTO portfolio_ticker_configs (portfolio_id, ticker_mode, allowed_tickers) "
            "VALUES ('p-mock', 'OPEN', '');"
        )
        conn.exec_driver_sql(
            "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark) "
            "VALUES ('s-mock-ic', 'p-mock', 'IRON_CONDOR', 50000.0, 50000.0, 50000.0);"
        )
        conn.exec_driver_sql(
            "INSERT INTO strategy_capital_ledgers (strategy_id, portfolio_id, strategy_type, starting_capital, current_nav, high_water_mark) "
            "VALUES ('s-mock-ss', 'p-mock', 'SHORT_STRANGLE', 50000.0, 50000.0, 50000.0);"
        )

    inject_res = handle_inject_mock_alerts({"portfolio_id": "p-mock"})
    assert inject_res["status"] == "SUCCESS"
    
    # We injected 5 mock alerts:
    # 1. AAPL, IRON_CONDOR (BPR 2000) -> Allowed
    # 2. NVDA, SHORT_STRANGLE (BPR 5000) -> Allowed
    # 3. MSFT, CALENDAR (BPR 1000) -> Strategy not allowed for YIELD_GEN (which only has IRON_CONDOR and SHORT_STRANGLE enabled)
    # 4. GOOGL, IRON_CONDOR (BPR 80000) -> Exceeds max BPR limits (0.15 * 100000 = 15000)
    # 5. AAPL, CALENDAR (BPR 500) -> Strategy not allowed
    # Therefore, exactly 2 trades should be routed.
    
    assert len(inject_res["results"]) == 2
    
    inbox = handle_get_execution_inbox({"portfolio_id": "p-mock"})["inbox"]
    assert len(inbox) == 2
    tickers = {t["ticker"] for t in inbox}
    assert tickers == {"AAPL", "NVDA"}

def test_handle_create_new_portfolio():
    # 1. Success Case
    params = {
        "portfolio_name": "Test Wizard Desk",
        "portfolio_type": "GROWTH",
        "total_budget": 12000.0,
        "ticker_mode": "SPECIFIC",
        "allowed_tickers": "aapl, nvda, tsla",
        "allowed_strategies": ["IRON_CONDOR", "SHORT_PUT", "ZEBRA"],
        "execution_mode": "AUTOPILOT",
        "max_bpr_pct": 25.0
    }
    
    res = handle_create_new_portfolio(params)
    assert res["status"] == "SUCCESS"
    pid = res["portfolio_id"]
    assert pid is not None
    
    # Verify DB values
    p_row = engine_context.execute_ssd_read("SELECT * FROM portfolios WHERE portfolio_id = ?;", pid)[0]
    assert p_row["portfolio_name"] == "Test Wizard Desk"
    assert p_row["portfolio_type"] == "GROWTH"
    assert float(p_row["total_budget"]) == 12000.0
    assert p_row["execution_mode"] == "AUTOPILOT"
    assert float(p_row["max_bpr_per_trade_pct"]) == 0.25
    
    t_row = engine_context.execute_ssd_read("SELECT * FROM portfolio_ticker_configs WHERE portfolio_id = ?;", pid)[0]
    assert t_row["ticker_mode"] == "SPECIFIC"
    # Verify uppercase conversion and stripping
    assert t_row["allowed_tickers"] == "AAPL,NVDA,TSLA"
    
    s_rows = engine_context.execute_ssd_read("SELECT * FROM strategy_capital_ledgers WHERE portfolio_id = ?;", pid)
    assert len(s_rows) == 3
    # Division: 12000 / 3 = 4000
    for s in s_rows:
        assert float(s["starting_capital"]) == 4000.0
        assert float(s["current_nav"]) == 4000.0
        
    # 2. Validation Guardrail Case (Empty strategies)
    bad_params = {
        "portfolio_name": "Bad Desk",
        "portfolio_type": "GROWTH",
        "total_budget": 12000.0,
        "ticker_mode": "SPECIFIC",
        "allowed_tickers": "AAPL",
        "allowed_strategies": [],
        "execution_mode": "AUTOPILOT",
        "max_bpr_pct": 25.0
    }
    res_bad = handle_create_new_portfolio(bad_params)
    assert res_bad["status"] == "ERROR"
    assert "allowed_strategies cannot be empty" in res_bad["message"]
