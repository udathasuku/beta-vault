import { Component, OnInit, signal, computed, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ActivatedRoute, Router } from '@angular/router';
import { PortfolioService } from '../../core/services/portfolio.service';
import { TickerMode } from '../../core/models/portfolio.model';

interface StrategyUI {
  id: string;
  name: string;
  type: string;
  weight: number;
  locked: boolean;
  allocationCeiling: number;
}

interface CategoryPresetUI {
  name: string;
  value: string;
  description: string;
  selected: boolean;
}

@Component({
  selector: 'app-portfolio-config',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './portfolio-config.component.html',
  styleUrls: ['./portfolio-config.component.scss']
})
export class PortfolioConfigComponent implements OnInit {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private portfolioService = inject(PortfolioService);

  // Identity
  portfolioId = '';
  portfolioName = 'Loading...';

  // FoF Governance
  executionMode = 'COPILOT';
  maxBprPerTradePct = 15;
  maxPortfolioBeta = 400;

  // Budget
  budget = 0;
  reserveCashPct = 10; // Defaults to 10%

  // Strategies
  multiStrategyMode = true;
  selectedSingleStrategy = '';
  strategies: StrategyUI[] = [];

  // Tickers
  tickerMode: TickerMode = 'OPEN';
  whitelistedTickers: string[] = [];
  categoryPresets: CategoryPresetUI[] = [
    { name: 'Magnificent 7', value: 'MAG7', description: 'AAPL, MSFT, NVDA, AMZN, META, GOOGL, TSLA', selected: false },
    { name: 'Broad Index ETFs', value: 'ETFS', description: 'SPY, QQQ, IWM, DIA', selected: false },
    { name: 'High-IV Russell 2000', value: 'RUT_HIGH_IV', description: 'Highly volatile small cap options', selected: false }
  ];

  // Scanner Config
  scannerConfig = {
    minOptionVolume: 10000,
    minShareVolume: 2000000,
    minPrice: 40,
    maxPrice: 600,
    ivPercentileThreshold: 40
  };

  // Form Dirtiness Tracking
  private initialFormState = '';

  ngOnInit(): void {
    // Make sure all portfolios are loaded so we can resolve the current portfolio info
    if (this.portfolioService.portfolios().length === 0) {
      this.portfolioService.loadAllPortfolios().subscribe(() => {
        this.resolveRoute();
      });
    } else {
      this.resolveRoute();
    }
  }

  private resolveRoute(): void {
    this.route.paramMap.subscribe(params => {
      const id = params.get('id');
      if (id) {
        this.portfolioId = id;
        this.loadPortfolioAndTelemetry();
      }
    });
  }

  private loadPortfolioAndTelemetry(): void {
    const portfolio = this.portfolioService.portfolios().find(p => p.portfolio_id === this.portfolioId);
    if (portfolio) {
      this.portfolioName = portfolio.name;
      this.budget = portfolio.total_budget;
    }

    this.portfolioService.selectPortfolio(this.portfolioId).subscribe((res: any) => {
      if (res && res.status === 'SUCCESS') {
        this.executionMode = res.execution_mode || 'COPILOT';
        this.maxBprPerTradePct = res.max_bpr_per_trade_pct ? Math.round(res.max_bpr_per_trade_pct * 100) : 15;
        this.maxPortfolioBeta = res.max_portfolio_beta !== undefined ? res.max_portfolio_beta : 400;
        
        // Load ticker whitelist if available
        if (res.ticker_mode) {
          this.tickerMode = res.ticker_mode;
        }
        if (res.allowed_tickers && this.tickerMode === 'SPECIFIC') {
          this.whitelistedTickers = res.allowed_tickers.split(',').map((t: string) => t.trim()).filter((t: string) => t.length > 0);
        } else {
          this.whitelistedTickers = [];
        }

        if (res.ledgers) {
          const totalBudget = this.budget;
          const nonReserveBudget = totalBudget * (1 - this.reserveCashPct / 100);
          
          const systemTypes = [
            { type: 'IRON_CONDOR', name: 'Iron Condor Selling', ceiling: 0.20 },
            { type: 'SHORT_STRANGLE', name: 'Short Strangle Selling', ceiling: 0.25 },
            { type: 'CALENDAR', name: 'Calendar Buying', ceiling: 0.15 }
          ];

          this.strategies = systemTypes.map(st => {
            const existing = res.ledgers.find((l: any) => l.strategy_type === st.type);
            let weight = 0;
            let id = existing ? existing.strategy_id : 'strat-' + this.portfolioId.slice(0, 8) + '-' + st.type.toLowerCase();
            if (existing && nonReserveBudget > 0) {
              weight = Math.round((existing.starting_capital / nonReserveBudget) * 100);
            }
            return {
              id: id,
              name: st.name,
              type: st.type,
              weight: weight,
              locked: false,
              allocationCeiling: existing && existing.volatility_reserve_pct
                ? (existing.volatility_reserve_pct / 100)
                : st.ceiling
            };
          });

          // Ensure weights sum to 100 in multi-mode if there is active allocation
          const activeStrats = this.strategies.filter(s => s.weight > 0);
          if (activeStrats.length > 0) {
            const sum = this.getWeightsSum();
            if (sum !== 100) {
              activeStrats[0].weight += (100 - sum);
            }
          }

          // If only one strategy had an active ledger in the DB, default to single mode
          if (res.ledgers.length === 1) {
            this.multiStrategyMode = false;
            this.selectedSingleStrategy = res.ledgers[0].strategy_id;
            this.onSingleStrategySelect();
          } else {
            this.multiStrategyMode = true;
            this.selectedSingleStrategy = res.ledgers[0]?.strategy_id || this.strategies[0].id;
          }
        } else {
          this.generateDefaultStrategies();
        }
      } else {
        // Mock fallback if telemetry fails or is empty
        this.generateDefaultStrategies();
      }

      this.captureInitialState();
    });
  }

  private generateDefaultStrategies(): void {
    const prefix = this.portfolioId ? this.portfolioId.slice(0, 8) : 'default';
    this.strategies = [
      { id: `strat-${prefix}-iron_condor`, name: 'Iron Condor Selling', type: 'IRON_CONDOR', weight: 40, locked: false, allocationCeiling: 0.20 },
      { id: `strat-${prefix}-short_strangle`, name: 'Short Strangle Selling', type: 'SHORT_STRANGLE', weight: 40, locked: false, allocationCeiling: 0.25 },
      { id: `strat-${prefix}-calendar`, name: 'Calendar Buying', type: 'CALENDAR', weight: 20, locked: false, allocationCeiling: 0.15 }
    ];
    this.selectedSingleStrategy = this.strategies[0].id;
    this.multiStrategyMode = true;
  }

  private getFriendlyStrategyName(type: string): string {
    switch (type) {
      case 'IRON_CONDOR': return 'Iron Condor Selling';
      case 'SHORT_STRANGLE': return 'Short Strangle Selling';
      case 'CALENDAR': return 'Calendar Buying';
      default: return type;
    }
  }

  // --- Actions ---

  goBack(): void {
    this.router.navigate(['/']);
  }

  validateBudget(): void {
    if (this.budget < 0) {
      this.budget = 0;
    }
  }

  setStrategyMode(multi: boolean): void {
    this.multiStrategyMode = multi;
    if (!multi) {
      // Single strategy mode - allocate 100% to selected single strategy
      if (!this.selectedSingleStrategy && this.strategies.length > 0) {
        this.selectedSingleStrategy = this.strategies[0].id;
      }
      this.onSingleStrategySelect();
    } else {
      // Redistribute weights to default: 40% Iron Condor, 40% Short Strangle, 20% Calendar Buying
      this.strategies.forEach(s => {
        if (s.type === 'IRON_CONDOR') s.weight = 40;
        else if (s.type === 'SHORT_STRANGLE') s.weight = 40;
        else if (s.type === 'CALENDAR') s.weight = 20;
      });
    }
  }

  onSingleStrategySelect(): void {
    this.strategies.forEach(s => {
      s.weight = s.id === this.selectedSingleStrategy ? 100 : 0;
    });
  }

  toggleLock(strat: StrategyUI): void {
    strat.locked = !strat.locked;
  }

  /**
   * Lock-and-Scale algorithm for weight sliders
   */
  onWeightSliderChange(strat: StrategyUI, event: any): void {
    const newVal = parseInt(event.target.value, 10);
    const oldVal = strat.weight;
    const delta = newVal - oldVal;

    // Find other unlocked strategies
    const otherUnlocked = this.strategies.filter(s => s.id !== strat.id && !s.locked);

    if (otherUnlocked.length === 0) {
      // Cannot adjust since all other options are locked
      // Force slider value back to original
      event.target.value = oldVal;
      strat.weight = oldVal;
      return;
    }

    // Temporarily update current strategy's weight
    strat.weight = newVal;

    const sumOtherUnlocked = otherUnlocked.reduce((sum, s) => sum + s.weight, 0);

    if (sumOtherUnlocked > 0) {
      // Scale other unlocked values proportionally
      otherUnlocked.forEach(s => {
        const share = s.weight / sumOtherUnlocked;
        const change = delta * share;
        s.weight = Math.max(0, Math.min(100, Math.round(s.weight - change)));
      });
    } else {
      // If other unlocked strategies are 0, distribute evenly
      const share = delta / otherUnlocked.length;
      otherUnlocked.forEach(s => {
        s.weight = Math.max(0, Math.min(100, s.weight - Math.round(share)));
      });
    }

    // Force sum to equal exactly 100 (resolve rounding discrepancies)
    const currentSum = this.getWeightsSum();
    if (currentSum !== 100) {
      const diff = 100 - currentSum;
      // Adjust the largest weight strategy amongst other unlocked strategies
      const adjustmentTarget = [...otherUnlocked].sort((a, b) => b.weight - a.weight)[0];
      if (adjustmentTarget) {
        adjustmentTarget.weight = Math.max(0, Math.min(100, adjustmentTarget.weight + diff));
      }
    }
  }

  getWeightsSum(): number {
    return this.strategies.reduce((sum, s) => sum + s.weight, 0);
  }

  // --- Tickers whitelisting controls ---

  onTickerModeChange(): void {
    // Reset whitelisted selections depending on mode if necessary
  }

  addTicker(inputEl: HTMLInputElement): void {
    const value = inputEl.value.trim().toUpperCase();
    if (value && !this.whitelistedTickers.includes(value)) {
      this.whitelistedTickers.push(value);
    }
    inputEl.value = '';
  }

  removeTicker(ticker: string): void {
    this.whitelistedTickers = this.whitelistedTickers.filter(t => t !== ticker);
  }

  updateCategories(): void {
    // Presets selected state changed
  }

  // --- Dirty and validation checks ---

  private captureInitialState(): void {
    this.initialFormState = JSON.stringify(this.getFormState());
  }

  getFormState() {
    return {
      budget: this.budget,
      reserveCashPct: this.reserveCashPct,
      multiStrategyMode: this.multiStrategyMode,
      selectedSingleStrategy: this.selectedSingleStrategy,
      strategyWeights: this.strategies.map(s => ({ id: s.id, weight: s.weight })),
      tickerMode: this.tickerMode,
      whitelistedTickers: [...this.whitelistedTickers].sort(),
      categories: this.categoryPresets.map(c => ({ value: c.value, selected: c.selected })),
      scanner: { ...this.scannerConfig },
      executionMode: this.executionMode,
      maxBprPerTradePct: this.maxBprPerTradePct,
      maxPortfolioBeta: this.maxPortfolioBeta
    };
  }

  isFormDirty(): boolean {
    return JSON.stringify(this.getFormState()) !== this.initialFormState;
  }

  isFormValid(): boolean {
    if (this.budget <= 0) return false;
    if (this.multiStrategyMode && this.getWeightsSum() !== 100) return false;
    if (this.maxBprPerTradePct < 1 || this.maxBprPerTradePct > 100) return false;
    if (this.maxPortfolioBeta < 0) return false;
    return true;
  }

  discardChanges(): void {
    if (this.initialFormState) {
      const state = JSON.parse(this.initialFormState);
      this.budget = state.budget;
      this.reserveCashPct = state.reserveCashPct;
      this.multiStrategyMode = state.multiStrategyMode;
      this.selectedSingleStrategy = state.selectedSingleStrategy;
      this.tickerMode = state.tickerMode;
      this.whitelistedTickers = [...state.whitelistedTickers];
      this.scannerConfig = { ...state.scanner };
      this.executionMode = state.executionMode || 'COPILOT';
      this.maxBprPerTradePct = state.maxBprPerTradePct !== undefined ? state.maxBprPerTradePct : 15;
      this.maxPortfolioBeta = state.maxPortfolioBeta !== undefined ? state.maxPortfolioBeta : 400;

      state.strategyWeights.forEach((sw: any) => {
        const strat = this.strategies.find(s => s.id === sw.id);
        if (strat) {
          strat.weight = sw.weight;
        }
      });

      state.categories.forEach((catState: any) => {
        const cat = this.categoryPresets.find(c => c.value === catState.value);
        if (cat) {
          cat.selected = catState.selected;
        }
      });
    }
  }

  saveConfiguration(): void {
    if (!this.isFormValid()) return;

    // Build comma-separated lists for tickers and categories
    let allowedTickers = '';
    let allowedCategories = '';

    if (this.tickerMode === 'SPECIFIC') {
      allowedTickers = this.whitelistedTickers.join(',');
    } else if (this.tickerMode === 'CATEGORIES') {
      allowedCategories = this.categoryPresets
        .filter(c => c.selected)
        .map(c => c.value)
        .join(',');
    } else if (this.tickerMode === 'OPEN') {
      // Store open parameters serialized or custom
      allowedTickers = `MIN_OPT_VOL:${this.scannerConfig.minOptionVolume},MIN_PRICE:${this.scannerConfig.minPrice},MAX_PRICE:${this.scannerConfig.maxPrice},IV_PCT:${this.scannerConfig.ivPercentileThreshold}`;
    }

    const strategyAllocations = this.strategies.map(s => ({
      strategy_type: s.type,
      weight: s.weight
    }));

    this.portfolioService.savePortfolioConfiguration({
      portfolio_id: this.portfolioId,
      total_budget: this.budget,
      ticker_mode: this.tickerMode,
      allowed_tickers: allowedTickers,
      allowed_categories: allowedCategories,
      strategy_allocations: strategyAllocations,
      reserve_cash_pct: this.reserveCashPct,
      execution_mode: this.executionMode,
      max_bpr_per_trade_pct: this.maxBprPerTradePct / 100,
      max_portfolio_beta: this.maxPortfolioBeta
    }).subscribe(success => {
      if (success) {
        // Re-capture state
        this.captureInitialState();
      }
    });
  }
}

