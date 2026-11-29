import { Injectable, signal, computed, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, catchError, map, of, tap } from 'rxjs';
import { 
  PortfolioSummaryResponse, 
  BetaVaultTelemetry, 
  PortfolioType, 
  TickerMode,
  PortfolioStatus
} from '../models/portfolio.model';

export interface PortfolioSummary {
  portfolio_id: string;
  name: string;
  type: PortfolioType;
  total_budget: number;
  nav: number;
  today_gain: number;
  today_gain_pct: number;
  total_gain: number;
  total_gain_pct: number;
  strategies: string;
  status: PortfolioStatus;
}

interface JsonRpcRequest {
  jsonrpc: '2.0';
  method: string;
  params?: any;
  id: number;
}

interface JsonRpcResponse<T> {
  jsonrpc: '2.0';
  result?: T;
  error?: {
    code: number;
    message: string;
  };
  id: number;
}

@Injectable({
  providedIn: 'root'
})
export class PortfolioService {
  private http = inject(HttpClient);
  private rpcUrl = '/api/rpc'; // JSON-RPC gateway endpoint
  private rpcId = 1;

  // Signal-based state management
  private _portfolios = signal<PortfolioSummary[]>([]);
  public portfolios = this._portfolios.asReadonly();

  private _selectedPortfolioId = signal<string | null>(null);
  public selectedPortfolioId = this._selectedPortfolioId.asReadonly();

  private _telemetry = signal<any | null>(null);
  public telemetry = this._telemetry.asReadonly();

  private _executionInbox = signal<any[]>([]);
  public executionInbox = this._executionInbox.asReadonly();

  private _closedTrades = signal<any[]>([]);
  public closedTrades = this._closedTrades.asReadonly();

  private _loading = signal<boolean>(false);
  public loading = this._loading.asReadonly();

  private _error = signal<string | null>(null);
  public error = this._error.asReadonly();

  private _systemStatus = signal<string>('ACTIVE');
  public systemStatus = this._systemStatus.asReadonly();

  // Computed state derivations
  public totalNAV = computed(() => 
    this._portfolios().reduce((acc, p) => acc + p.nav, 0)
  );

  public totalBudget = computed(() => 
    this._portfolios().reduce((acc, p) => acc + p.total_budget, 0)
  );

  public aggregateGain = computed(() => 
    this._portfolios().reduce((acc, p) => acc + p.total_gain, 0)
  );

  public aggregateGainPct = computed(() => {
    const totalBudget = this.totalBudget();
    if (totalBudget === 0) return 0;
    return (this.aggregateGain() / totalBudget);
  });

  public selectedPortfolio = computed(() => {
    const id = this._selectedPortfolioId();
    if (!id) return null;
    return this._portfolios().find(p => p.portfolio_id === id) || null;
  });

  /**
   * Helper to perform a JSON-RPC request.
   */
  private callRpc<T>(method: string, params: any = {}): Observable<T> {
    const body: JsonRpcRequest = {
      jsonrpc: '2.0',
      method,
      params,
      id: this.rpcId++
    };

    return this.http.post<JsonRpcResponse<T>>(this.rpcUrl, body).pipe(
      map(response => {
        if (response.error) {
          throw new Error(response.error.message || `RPC Error code: ${response.error.code}`);
        }
        if (response.result === undefined) {
          throw new Error('No result returned from RPC call');
        }
        return response.result;
      }),
      catchError(err => {
        const errMsg = err.message || 'Unknown network error';
        this._error.set(errMsg);
        throw err;
      })
    );
  }

  /**
   * Fetch all portfolios and update state.
   */
  public loadAllPortfolios(): Observable<PortfolioSummary[]> {
    this._loading.set(true);
    this._error.set(null);
    return this.callRpc<{ status: string; portfolios: any[]; system_status?: string }>('get_all_portfolios_summary').pipe(
      map(res => {
        if (res.status === 'SUCCESS') {
          if (res.system_status) {
            this._systemStatus.set(res.system_status);
          }
          return res.portfolios.map(p => ({
            portfolio_id: p.portfolio_id,
            name: p.portfolio_name,
            type: p.portfolio_type as PortfolioType,
            total_budget: p.total_budget || 0,
            nav: p.current_nav || 0,
            today_gain: (p.total_gain_usd || 0) * 0.12, // Mock today's slice of lifetime gain
            today_gain_pct: 0.0025, // 0.25% daily gain baseline
            total_gain: p.total_gain_usd || 0,
            total_gain_pct: (p.total_gain_pct || 0) / 100, // format percentage
            strategies: p.portfolio_type === 'YIELD_GEN' ? 'IRON_CONDOR, SHORT_STRANGLE' : 'CALENDAR',
            status: 'ACTIVE' as const
          }));
        }
        throw new Error('Failed to retrieve portfolios summary.');
      }),
      tap(portfolios => {
        this._portfolios.set(portfolios);
        this._loading.set(false);
      }),
      catchError(err => {
        this._loading.set(false);
        return of([]);
      })
    );
  }


  /**
   * Select a portfolio and load its telemetry details.
   */
  public selectPortfolio(portfolioId: string): Observable<BetaVaultTelemetry | null> {
    this._selectedPortfolioId.set(portfolioId);
    this._loading.set(true);
    this._error.set(null);

    return this.callRpc<any>('get_betavault_telemetry', { portfolio_id: portfolioId }).pipe(
      map(res => {
        if (res.status === 'SUCCESS') {
          // Map telemetry response fields on res directly to retain ledgers and other properties
          res.vix = res.sofr_rate;
          res.vix_1d_pct_change = 0;
          res.active_regime = res.system_status === 'HALTED_SYSTEMIC_DRAWDOWN' ? 'SYSTEMIC_BREAKER' : 'STANDARD';
          res.risk_multiplier = res.system_status === 'HALTED_SYSTEMIC_DRAWDOWN' ? 0.0 : 1.0;
          res.next_macro_event = 'SOFR Rate: ' + res.sofr_rate;
          return res;
        }
        throw new Error('Failed to retrieve portfolio telemetry.');
      }),
      tap(telemetryData => {
        this._telemetry.set(telemetryData);
        this._loading.set(false);
      }),
      catchError(err => {
        this._loading.set(false);
        this._telemetry.set(null);
        return of(null);
      })
    );
  }

  /**
   * Fetch execution inbox for selected portfolio.
   */
  public loadExecutionInbox(portfolioId: string): Observable<any[]> {
    return this.callRpc<{ status: string; inbox: any[] }>('get_execution_inbox', { portfolio_id: portfolioId }).pipe(
      map(res => res.status === 'SUCCESS' ? res.inbox : []),
      tap(inbox => this._executionInbox.set(inbox)),
      catchError(() => of([]))
    );
  }

  /**
   * Fetch closed trades log for selected portfolio.
   */
  public loadClosedTradesLog(portfolioId: string): Observable<any[]> {
    return this.callRpc<{ status: string; closed_trades: any[] }>('get_closed_trades_log', { portfolio_id: portfolioId }).pipe(
      map(res => res.status === 'SUCCESS' ? res.closed_trades : []),
      tap(trades => this._closedTrades.set(trades)),
      catchError(() => of([]))
    );
  }

  /**
   * Execute a trade from the COPILOT execution inbox.
   */
  public executeQueuedTrade(tradeId: string): Observable<boolean> {
    return this.callRpc<{ status: string }>('execute_queued_trade', { trade_id: tradeId }).pipe(
      map(res => res.status === 'SUCCESS'),
      tap(success => {
        if (success) {
          const id = this._selectedPortfolioId();
          if (id) {
            this.loadExecutionInbox(id).subscribe();
            this.selectPortfolio(id).subscribe();
          }
        }
      }),
      catchError(() => of(false))
    );
  }

  /**
   * Close and resolve an active trade with simulated win/loss outcome.
   */
  public resolveSimulatedTrade(tradeId: string, outcome: 'WIN' | 'LOSS'): Observable<boolean> {
    return this.callRpc<{ status: string }>('resolve_simulated_trade', { trade_id: tradeId, outcome }).pipe(
      map(res => res.status === 'SUCCESS'),
      tap(success => {
        if (success) {
          const id = this._selectedPortfolioId();
          if (id) {
            this.loadExecutionInbox(id).subscribe();
            this.loadClosedTradesLog(id).subscribe();
            this.selectPortfolio(id).subscribe();
          }
        }
      }),
      catchError(() => of(false))
    );
  }

  /**
   * Trigger mock alerts injection to test desk heads.
   */
  public injectMockAlerts(portfolioId: string): Observable<boolean> {
    return this.callRpc<{ status: string }>('inject_mock_alerts', { portfolio_id: portfolioId }).pipe(
      map(res => res.status === 'SUCCESS'),
      tap(success => {
        if (success) {
          this.loadExecutionInbox(portfolioId).subscribe();
          this.selectPortfolio(portfolioId).subscribe();
        }
      }),
      catchError(() => of(false))
    );
  }

  /**
   * Create a new portfolio.
   */
  public createPortfolio(config: {
    portfolio_name: string;
    portfolio_type: PortfolioType;
    total_budget: number;
    ticker_mode: TickerMode;
    allowed_tickers: string;
    allowed_categories: string;
    execution_mode?: string;
    max_bpr_per_trade_pct?: number;
    max_portfolio_beta?: number;
  }): Observable<string | null> {
    this._loading.set(true);
    this._error.set(null);

    return this.callRpc<{ status: string; portfolio_id: string }>('create_portfolio', config).pipe(
      map(res => {
        if (res.status === 'SUCCESS') {
          return res.portfolio_id;
        }
        return null;
      }),
      tap(portfolioId => {
        this._loading.set(false);
        if (portfolioId) {
          this.loadAllPortfolios().subscribe();
        }
      }),
      catchError(err => {
        this._loading.set(false);
        return of(null);
      })
    );
  }

  /**
   * Create a new custom portfolio via the Phase 7 wizard.
   */
  public createNewPortfolio(config: {
    portfolio_name: string;
    portfolio_type: PortfolioType;
    total_budget: number;
    ticker_mode: TickerMode;
    allowed_tickers: string;
    allowed_strategies: string[];
    execution_mode: string;
    max_bpr_pct: number;
  }): Observable<string | null> {
    this._loading.set(true);
    this._error.set(null);

    return this.callRpc<{ status: string; portfolio_id: string }>('create_new_portfolio', config).pipe(
      map(res => {
        if (res.status === 'SUCCESS') {
          return res.portfolio_id;
        }
        return null;
      }),
      tap(portfolioId => {
        this._loading.set(false);
        if (portfolioId) {
          this.loadAllPortfolios().subscribe();
        }
      }),
      catchError(err => {
        this._loading.set(false);
        return of(null);
      })
    );
  }

  /**
   * Save configuration parameters for a portfolio.
   */
  public savePortfolioConfiguration(config: {
    portfolio_id: string;
    total_budget: number;
    ticker_mode: TickerMode;
    allowed_tickers: string;
    allowed_categories: string;
    strategy_allocations?: { strategy_type: string; weight: number }[];
    reserve_cash_pct?: number;
    execution_mode?: string;
    max_bpr_per_trade_pct?: number;
    max_portfolio_beta?: number;
  }): Observable<boolean> {
    this._loading.set(true);
    this._error.set(null);

    return this.callRpc<{ status: string; message: string }>('save_portfolio_configuration', config).pipe(
      map(res => res.status === 'SUCCESS'),
      tap(success => {
        this._loading.set(false);
        if (success) {
          // Reload all portfolios to update the local signal state
          this.loadAllPortfolios().subscribe();
        }
      }),
      catchError(err => {
        this._loading.set(false);
        return of(false);
      })
    );
  }

  /**
   * Clear active selection.
   */
  public clearSelection(): void {
    this._selectedPortfolioId.set(null);
    this._telemetry.set(null);
    this._executionInbox.set([]);
    this._closedTrades.set([]);
  }
}
