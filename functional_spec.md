# Functional Specification: BetaVault (v1.3)

This specification establishes the executive portfolio management layer sitting above the tactical quant engine. It defines how capital is structured hierarchically, ring-fenced, tracked, and dynamically adjusted by senior portfolio manager agents based on macroeconomic regimes, margins, and user-configured risk settings.

---

## 1. Executive Agent Matrix

The system introduces a specialized triumvirate of executive agents to manage capital governance, separating trade generation from capital preservation.

| Agent Name | Role | Responsibilities |
| --- | --- | --- |
| **Kubera** | Liquidity Overseer | Allocates portfolio budgets to strategy sub-ledgers; manages cash-margin utilization, respects portfolio reserve buffers, handles deposits/withdrawals, and routes capital. |
| **Chitragupta** | Performance Accountant | Computes rolling performance vectors (1D, 1W, 1M, 1Q) and risk metrics (Sharpe, Sortino) for portfolios and strategy sub-ledgers. Updates High-Water Marks daily using MtM Net Asset Value (NAV). |
| **Brihaspati** | Macro Risk Controller | Monitors VIX and macroeconomic events (CPI, FOMC). Adjusts portfolio exposure ceilings and overlays risk-off multipliers dynamically. Triggers systemic circuit breakers. |

---

## 2. Core Functional Modules & Data Architecture

### 2.1 Database Ledger Schema
We implement a **Double-Ledger Pattern** with a current state snapshot table and an immutable historical log to ensure data integrity and full auditability.

```sql
-- 1. Create Portfolios Core Table
CREATE TABLE portfolios (
    portfolio_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    portfolio_name VARCHAR(100) NOT NULL UNIQUE,
    portfolio_type VARCHAR(50) NOT NULL,               -- e.g., 'YIELD_GEN', 'TAIL_HEDGE', 'GROWTH', 'ALL_WEATHER'
    budget NUMERIC(18, 4) NOT NULL DEFAULT 0.0000 CHECK (budget >= 0), -- Total allocated capital limit
    allocation_mode VARCHAR(20) NOT NULL DEFAULT 'DYNAMIC' CHECK (allocation_mode IN ('STATIC', 'DYNAMIC')),
    reserve_cash_pct NUMERIC(4, 3) NOT NULL DEFAULT 0.100, -- 10% Cash reserve buffer
    current_cash NUMERIC(18, 4) NOT NULL DEFAULT 0.0000,      -- Total uncommitted cash available
    allocated_margin NUMERIC(18, 4) NOT NULL DEFAULT 0.0000,    -- Margin currently locked by broker
    unrealized_pnl NUMERIC(18, 4) NOT NULL DEFAULT 0.0000,      -- Floating open position P/L
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',               -- 'ACTIVE', 'INACTIVE', 'SUSPENDED'
    ticker_mode VARCHAR(20) NOT NULL CHECK (ticker_mode IN ('SPECIFIC', 'CATEGORIES', 'OPEN')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 2. Create Portfolio Ticker Constraints Table
CREATE TABLE portfolio_ticker_rules (
    portfolio_id UUID NOT NULL REFERENCES portfolios(portfolio_id) ON DELETE CASCADE,
    rule_type VARCHAR(30) NOT NULL CHECK (rule_type IN ('SPECIFIC_TICKER', 'ASSET_CATEGORY')),
    rule_value VARCHAR(50) NOT NULL, -- e.g., 'AAPL' (for whitelists) or 'TECH' (for categories)
    PRIMARY KEY (portfolio_id, rule_type, rule_value)
);

-- 3. Refactored Strategy Sub-Ledger Table
CREATE TABLE strategy_capital_ledgers (
    strategy_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    portfolio_id UUID NOT NULL REFERENCES portfolios(portfolio_id) ON DELETE CASCADE,
    strategy_name VARCHAR(100) NOT NULL,
    strategy_type VARCHAR(50) NOT NULL,                 -- e.g., 'IRON_CONDOR', 'SHORT_STRANGLE', 'CALENDAR'
    target_weight NUMERIC(4, 3) NOT NULL DEFAULT 0.000,    -- Target allocation weight (e.g. 0.400 for 40% if dynamic)
    allocated_budget NUMERIC(18, 4) NOT NULL,             -- Absolute dollar budget limit
    current_cash NUMERIC(18, 4) NOT NULL DEFAULT 5000.0000,
    allocated_margin NUMERIC(18, 4) NOT NULL DEFAULT 0.0000,
    unrealized_pnl NUMERIC(18, 4) NOT NULL DEFAULT 0.0000,
    high_water_mark NUMERIC(18, 4) NOT NULL DEFAULT 5000.0000,
    hwm_timestamp TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    daily_pnl_pct NUMERIC(8, 6) NOT NULL DEFAULT 0.000000,
    weekly_pnl_pct NUMERIC(8, 6) NOT NULL DEFAULT 0.000000,
    monthly_pnl_pct NUMERIC(8, 6) NOT NULL DEFAULT 0.000000,
    quarterly_pnl_pct NUMERIC(8, 6) NOT NULL DEFAULT 0.000000,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    allocation_ceiling NUMERIC(4, 3) NOT NULL DEFAULT 0.200,    -- Max fraction of NAV per trade (e.g. 20%)
    ticker_mode VARCHAR(20) NOT NULL DEFAULT 'SPECIFIC' CHECK (ticker_mode IN ('SPECIFIC', 'CATEGORY', 'OPEN')),
    ticker_config JSONB NOT NULL,                               -- Stores rules, categories, or scanner settings
    last_updated TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 4. Immutable Strategy Ledger History (Audit Trail)
CREATE TABLE strategy_ledger_entries (
    entry_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    strategy_id UUID NOT NULL REFERENCES strategy_capital_ledgers(strategy_id) ON DELETE CASCADE,
    entry_date DATE NOT NULL,
    entry_type VARCHAR(20) NOT NULL CHECK (entry_type IN ('SETTLEMENT', 'DEPOSIT', 'WITHDRAWAL', 'REALLOCATION', 'ADJUSTMENT')),
    amount NUMERIC(18, 4) NOT NULL,                             -- Delta change (+/-)
    resulting_cash NUMERIC(18, 4) NOT NULL,                     -- Value after transaction
    resulting_margin NUMERIC(18, 4) NOT NULL,                   -- Locked margin after transaction
    resulting_nav NUMERIC(18, 4) NOT NULL,                      -- Net Asset Value (resulting_cash + unrealized_pnl)
    high_water_mark NUMERIC(18, 4) NOT NULL,                    -- HWM post-transaction
    related_trade_id VARCHAR(100),                              -- Reference to trade logs (if applicable)
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 5. Portfolio Ledger entries (Daily Snapshots for Aggregate Charts)
CREATE TABLE portfolio_ledger_entries (
    entry_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    portfolio_id UUID NOT NULL REFERENCES portfolios(portfolio_id) ON DELETE CASCADE,
    entry_date DATE NOT NULL,
    nav NUMERIC(18, 4) NOT NULL,                                -- Sum of child strategies + unallocated cash
    today_pnl NUMERIC(18, 4) NOT NULL,
    today_pnl_pct NUMERIC(8, 6) NOT NULL,
    total_pnl NUMERIC(18, 4) NOT NULL,
    total_pnl_pct NUMERIC(8, 6) NOT NULL,
    high_water_mark NUMERIC(18, 4) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT unique_portfolio_date_entry UNIQUE (portfolio_id, entry_date)
);

-- 6. Macro Regime Audit Log
CREATE TABLE macro_regime_log (
    regime_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    regime_mode VARCHAR(20) NOT NULL,                           -- 'STANDARD', 'HAZARD', 'RESTRICTED', 'SYSTEMIC_BREAKER'
    trigger_reason VARCHAR(255) NOT NULL,                       -- e.g., 'VIX > 25', 'FOMC Announcement'
    multiplier_applied NUMERIC(4, 3) NOT NULL,                  -- e.g., 0.500, 0.250, 0.000
    start_time TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    end_time TIMESTAMP WITH TIME ZONE
);

-- Indexes for performance
CREATE INDEX idx_portfolio_entries_query ON portfolio_ledger_entries (portfolio_id, entry_date DESC);
CREATE INDEX idx_strategy_ledgers_fk ON strategy_capital_ledgers (portfolio_id);
CREATE INDEX idx_strategy_entries_query ON strategy_ledger_entries (strategy_id, entry_date DESC);
```

### 2.2 Time-Series Capital Aggregator Loop (Daily Settlement)
Every afternoon post-market close (4:30 PM EST), **Chitragupta** executes the daily settlement sequence:
1. **Mark-to-Market Valuation**: Computes the net cash, margin locked, and `unrealized_pnl` of all active positions.
2. **Strategy-Level Math**: Updates the NAV and High-Water Mark for each strategy ledger in `strategy_capital_ledgers`. Calculates rolling percentage returns and Sharpe/Sortino ratios.
3. **Portfolio-Level Aggregation**: Sums current cash, margins, and unrealized P/L from child strategies to calculate the parent portfolio NAV.
4. **Historical Snapshotting**: Writes records to `portfolio_ledger_entries` and `strategy_ledger_entries`.
5. **Thread-Safety & Locking**: Implements row-level locking (`SELECT FOR UPDATE`) on the ledger tables to prevent concurrency races.
6. **Idempotency**: Implements unique date-and-strategy / date-and-portfolio constraints to prevent double-settlement.

#### High-Water Mark Adjustments for External Capital Flows
To prevent external deposits or withdrawals from distorting the organic high-water mark:
* **Deposit Rule**: $\text{New HWM} = \text{Old HWM} + \text{Deposit Amount}$
* **Withdrawal Rule**: $\text{New HWM} = \max(\text{New NAV}, \text{Old HWM} - \text{Withdrawal Amount})$

---

## 3. Compounding-Aware Sizing & Safety Guard

When Sahadeva generates a trade alert, **Kubera** intercepts and calculates the maximum allocatable capital using the following formula:

$$\text{Max Capital Allocation} = \max\left(0, (\text{NAV} - \text{Reserved Capital})\right) \times \text{Allocation Ceiling} \times \text{RLAT Sizing Multiplier} \times \text{Brihaspati Risk Multiplier}$$

* **Reserved Capital**: A risk buffer designed to prevent total cash depletion. Defaults to $\text{NAV} \times 10\%$.
* **Allocation Constraints by Strategy Type**:
  * *Net Buying (Debit) Strategies* (e.g. Calendars): Max Capital Allocation represents the maximum premium paid.
  * *Net Selling (Credit) Strategies* (e.g. Strangles, Iron Condors): Max Capital Allocation represents the **Maintenance Margin Required (MMR)** or **Buying Power Reduction (BPR)**.
* **Liquidity Protection**: If executing a trade would cause a strategy’s `allocated_margin` to exceed `allocated_budget` or breach the portfolio’s `reserve_cash` threshold, Kubera blocks execution.
* **Deactivation Circuit Breaker**: If a strategy's NAV drops below $40\%$ of its starting capital ($2,000 baseline on a $5,000 seed), Kubera automatically marks the status as `SUSPENDED`, blocking any new entry alerts until manually overridden or refunded.

---

## 4. Macro Regime Overlays & Risk-Off Behavior

**Brihaspati** monitors volatility indices and scheduled macroeconomic releases, adjusting the `Brihaspati Risk Multiplier` dynamically:

| Regime Mode | Trigger Conditions | Risk Multiplier | Max Portfolio Exposure | Exit Conditions |
| --- | --- | --- | --- | --- |
| **STANDARD** | VIX < 22 AND No FOMC/CPI within 24 hours | `1.00` | 100% of Max Leverage | Default State |
| **HAZARD** | VIX $\ge$ 25 OR VIX 1D % Change > +20% | `0.50` | 50% of Max Leverage | VIX < 22 for 3 consecutive trading days |
| **RESTRICTED** | $\le$ 24 hours prior to CPI/FOMC release | `0.25` (0.00 for Calendars/Strangles) | 25% of Max Leverage | 2 hours post-announcement, VIX < 25 |
| **SYSTEMIC BREAKER** | Portfolio Drawdown $\ge$ 15% from Aggregate HWM | `0.00` (Halt all trades) | 0% (Halt new entries & reduce risk by 50%) | Manual Allocator Override |

---

## 5. UI Dashboard Blueprint (AlphaVault Sovereign Allocator)

The interface is structured into three primary screens: the Home/Landing Page, the Performance/Detail Page, and the Configuration/Settings Page.

### 5.1 Home/Landing Page (Portfolio Directory)
A top-level directory displaying all active capital containers.
* **Views**: Toggleable between **Table View** and **List View** layouts.
* **Metrics per Portfolio**:
  * **Portfolio Name** and **Type** (e.g., Yield Generation, Tail Risk Hedging).
  * **Net Asset Value (NAV)**: Cash + Unrealized P/L.
  * **Today's Gain / Today's % Gain** (Color-coded: Green/Red).
  * **Total Gain / Total % Gain** (Lifetime realized P/L + unrealized P/L vs. initial budget).
  * **Associated Strategies**: Small visual pill-tags displaying active strategies (e.g., `[Iron Condor]`, `[Short Strangle]`).
* **Navigation**: Clicking on any portfolio card or row routes the user directly to its **Performance/Detail Page**.

### 5.2 Performance/Detail Page (Performance Dashboard)
The core dashboard dedicated to a single portfolio:
* **Corporate Metric Strip**: Global Portfolio NAV, Aggregate Realized P/L, Global Drawdown Metric, and active **Macro Risk Mode Status** (driven by Brihaspati).
* **Strategy Compounding Leaderboard**: Grid cards detailing strategy-level balances, margin utilization, and rolling 1D, 1W, 1M, 1Q performance.
* **Historical Equity Curve**: Compounding growth charts comparing child strategies against the total portfolio NAV (Linear/Log toggles, index benchmark overlay).
* **Risk-Adjusted Quality Matrix**: Strategy Sharpe and Sortino ratios, Expectancy, and Ticker Profit Distribution charts.

### 5.3 Portfolio Configuration/Settings Page
A dedicated setup panel for configuring capital and asset allocation parameters:
* **Budget Configuration**:
  * **Portfolio-Level Budget**: Input field to set the global dollar cap (e.g., $100,000).
  * **Reserve Cash Buffer**: Slider to set the liquidity reserve percentage (0% to 30%).
  * **Strategy Allocation Builder**:
    * If **Single-Strategy Mode** is active, allocates 100% of the non-reserve budget to one selected strategy.
    * If **Multi-Strategy Mode** is active, provides sliders to assign weights (e.g., 40% Iron Condor, 60% Short Strangle). Enforces that total weights sum to 100%.
* **Ticker Selection Panel**:
  * Configurable per strategy:
    * **Specific Tickers**: Add/Remove chips to form a whitelist of target underlyings (e.g., `["AAPL", "MSFT"]`).
    * **Ticker Categories**: Checkboxes to select preset groupings (e.g., `Magnificent 7`, `Broad Index ETFs`, `High-IV Russell 2000`).
    * **Open Tickers (Scanner Engine)**: Toggles a rules-based filter. Includes inputs for:
      * Minimum Daily Option Volume (e.g., > 10,000).
      * Minimum Average Daily Underlying Volume (e.g., > 2M shares).
      * Stock Price Range (e.g., Min $40, Max $600).
      * IV Percentile Threshold (e.g., > 40th percentile).

---

## 6. Real-Time Aggregation & Alert Validation Engine

### 6.1 Landing Page Aggregation (SQL Query)
This query computes the required dashboard landing fields dynamically:

```sql
WITH current_portfolio_aggregates AS (
    SELECT 
        p.portfolio_id,
        p.portfolio_name AS name,
        p.portfolio_type AS type,
        p.budget,
        COALESCE(SUM(s.current_cash + s.unrealized_pnl), 0) AS total_nav,
        -- Total realized gain/loss based on current NAV vs initial allocated budget
        COALESCE(SUM(s.current_cash + s.unrealized_pnl), 0) - p.budget AS total_gain,
        -- Calculate percentage gain
        CASE 
            WHEN p.budget > 0 THEN (COALESCE(SUM(s.current_cash + s.unrealized_pnl), 0) - p.budget) / p.budget 
            ELSE 0 
        END AS total_gain_pct,
        -- Aggregated running strategies list
        STRING_AGG(s.strategy_type, ', ') AS strategies_list
    FROM portfolios p
    LEFT JOIN strategy_capital_ledgers s ON p.portfolio_id = s.portfolio_id AND s.is_active = TRUE
    GROUP BY p.portfolio_id, p.portfolio_name, p.portfolio_type, p.budget
),
today_performance AS (
    -- Fetch today's aggregate settlements
    SELECT 
        portfolio_id,
        SUM(amount) AS today_gain,
        -- Today's percentage gain relative to yesterday's closing capital
        SUM(amount) / NULLIF(SUM(resulting_nav - amount), 0) AS today_gain_pct
    FROM strategy_ledger_entries
    WHERE entry_date = CURRENT_DATE AND entry_type = 'SETTLEMENT'
    GROUP BY portfolio_id
)
SELECT 
    c.portfolio_id,
    c.name,
    c.type,
    c.total_nav AS nav,
    COALESCE(t.today_gain, 0) AS today_gain,
    COALESCE(t.today_gain_pct, 0) AS today_gain_pct,
    c.total_gain,
    c.total_gain_pct,
    COALESCE(c.strategies_list, 'None') AS strategies
FROM current_portfolio_aggregates c
LEFT JOIN today_performance t ON c.portfolio_id = t.portfolio_id;
```

### 6.2 Alert Ticker Validation (Python Engine)
```python
from enum import Enum
from typing import List
from pydantic import BaseModel

class TickerMode(str, Enum):
    SPECIFIC = "SPECIFIC"
    CATEGORIES = "CATEGORIES"
    OPEN = "OPEN"

class TickerRule(BaseModel):
    rule_type: str  # 'SPECIFIC_TICKER' or 'ASSET_CATEGORY'
    rule_value: str

def validate_alert_ticker(
    ticker: str,
    ticker_mode: TickerMode,
    ticker_rules: List[TickerRule],
    ticker_category_map: dict  # Matches tickers to categories, e.g., {'AAPL': 'TECH'}
) -> bool:
    """
    Returns True if the ticker is allowed to trade in this portfolio, False otherwise.
    """
    # 1. Open Mode: Allow all tickers
    if ticker_mode == TickerMode.OPEN:
        return True
        
    # 2. Specific Mode: Check exact match in rules whitelist
    if ticker_mode == TickerMode.SPECIFIC:
        allowed_symbols = {r.rule_value for r in ticker_rules if r.rule_type == 'SPECIFIC_TICKER'}
        return ticker in allowed_symbols
        
    # 3. Categories Mode: Check if ticker's category is whitelisted
    if ticker_mode == TickerMode.CATEGORIES:
        allowed_categories = {r.rule_value for r in ticker_rules if r.rule_type == 'ASSET_CATEGORY'}
        ticker_category = ticker_category_map.get(ticker)
        return ticker_category in allowed_categories
        
    return False
```

---

## 7. Verification & Testing Plan

### 7.1 Automated Integration Test Cases
* `test_portfolio_capital_isolation`: Asserts that a margin-restricted strategy in Portfolio A cannot consume available cash assigned to Portfolio B.
* `test_dynamic_weight_compounding`: Verifies that an increase in Portfolio-level NAV increases the trade sizing limit proportionally for all child strategies based on their target weights.
* `test_reserve_cash_lock`: Verifies that Kubera blocks a trade when execution would reduce cash below the configured Portfolio Reserve Cash Buffer.
* `test_ticker_scanner_rules`: Mocks market data feeds and verifies that "Open Tickers" mode filters out low-liquidity/penny stock options while correctly approving highly liquid symbols (e.g., SPY, AAPL).
* `test_sizing_fails_on_ticker_exclusion`: Verifies that if Sahadeva generates an alert for `NVDA` inside a portfolio with ticker_mode `SPECIFIC` that only whitelists `AAPL`, the trade is rejected.
* `test_portfolio_budget_allocation_cap`: Verifies that the sum of starting capital allocated to child strategies cannot exceed the parent portfolio's budget limit.
* `test_portfolio_aggregates_math`: Inserts mock historical strategy ledger records and asserts the dynamic SQL aggregation matches portfolio-level arithmetic.
* `test_hwm_adjustment_on_cashflows`: Verifies that adding deposits or making withdrawals adjusts the HWM without distorting historical drawdown math.
