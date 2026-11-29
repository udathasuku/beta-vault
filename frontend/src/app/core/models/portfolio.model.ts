export interface TickerRule {
  rule_type: 'SPECIFIC_TICKER' | 'ASSET_CATEGORY';
  rule_value: string;
}

export type PortfolioType = 'YIELD_GEN' | 'TAIL_HEDGE' | 'GROWTH' | 'ALL_WEATHER';
export type AllocationMode = 'STATIC' | 'DYNAMIC';
export type PortfolioStatus = 'ACTIVE' | 'INACTIVE' | 'SUSPENDED';
export type TickerMode = 'SPECIFIC' | 'CATEGORIES' | 'OPEN';

export interface Portfolio {
  portfolio_id: string;
  portfolio_name: string;
  portfolio_type: PortfolioType;
  budget: number;
  allocation_mode: AllocationMode;
  reserve_cash_pct: number;
  current_cash: number;
  allocated_margin: number;
  unrealized_pnl: number;
  status: PortfolioStatus;
  ticker_mode: TickerMode;
  created_at?: string;
  updated_at?: string;
  strategies?: StrategyLedger[];
  ticker_rules?: TickerRule[];
}

export type StrategyType = 'IRON_CONDOR' | 'SHORT_STRANGLE' | 'CALENDAR';

export interface StrategyLedger {
  strategy_id: string;
  portfolio_id: string;
  strategy_name: string;
  strategy_type: StrategyType;
  target_weight: number; // weight value (e.g. 0.40 for 40%)
  allocated_budget: number;
  current_cash: number;
  allocated_margin: number;
  unrealized_pnl: number;
  high_water_mark: number;
  hwm_timestamp?: string;
  daily_pnl_pct: number;
  weekly_pnl_pct: number;
  monthly_pnl_pct: number;
  quarterly_pnl_pct: number;
  is_active: boolean;
  allocation_ceiling: number;
  ticker_mode: 'SPECIFIC' | 'CATEGORY' | 'OPEN';
  ticker_config: {
    specific_tickers?: string[];
    ticker_categories?: string[];
    open_scanner?: {
      min_option_volume: number;
      min_underlying_volume: number;
      min_stock_price: number;
      max_stock_price: number;
      min_iv_percentile: number;
    };
  };
  last_updated?: string;
}

export interface PortfolioSummaryResponse {
  portfolio_id: string;
  name: string;
  type: PortfolioType;
  nav: number;
  today_gain: number;
  today_gain_pct: number;
  total_gain: number;
  total_gain_pct: number;
  strategies: string; // e.g. "IRON_CONDOR, SHORT_STRANGLE"
}

export interface BetaVaultTelemetry {
  vix: number;
  vix_1d_pct_change: number;
  active_regime: 'STANDARD' | 'HAZARD' | 'RESTRICTED' | 'SYSTEMIC_BREAKER';
  risk_multiplier: number;
  macro_event_countdown_hours?: number;
  next_macro_event?: string;
}
