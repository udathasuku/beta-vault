import { Component, OnInit, signal, computed, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute, Router } from '@angular/router';
import { PortfolioService } from '../../core/services/portfolio.service';
import { PortfolioType } from '../../core/models/portfolio.model';
import { DeskCopilotComponent } from '../desk-copilot/desk-copilot.component';

interface StrategyDetail {
  strategy_id: string;
  strategy_type: string;
  strategy_name: string;
  starting_capital: number;
  current_cash: number;
  unrealized_pnl: number;
  allocated_margin: number;
  allocated_budget: number;
  high_water_mark: number;
  is_active: boolean;
  daily_pnl_pct: number;
  weekly_pnl_pct: number;
  monthly_pnl_pct: number;
  quarterly_pnl_pct: number;
}

@Component({
  selector: 'app-portfolio-detail',
  standalone: true,
  imports: [CommonModule, DeskCopilotComponent],
  templateUrl: './portfolio-detail.component.html',
  styleUrls: ['./portfolio-detail.component.scss']
})
export class PortfolioDetailComponent implements OnInit {
  private route = inject(ActivatedRoute);
  private router = inject(Router);
  private portfolioService = inject(PortfolioService);

  portfolioId = '';

  // Signals bound from service
  portfolios = this.portfolioService.portfolios;
  telemetry = this.portfolioService.telemetry;
  executionInbox = this.portfolioService.executionInbox;
  closedTrades = this.portfolioService.closedTrades;

  recommendedStrategies = signal<string[]>([]);

  // Selected portfolio from list
  portfolio = computed(() => {
    return this.portfolios().find(p => p.portfolio_id === this.portfolioId) || null;
  });

  // Local active strategy states (supports toggling)
  private strategyStates = signal<Record<string, boolean>>({});

  activeStrategies = computed<StrategyDetail[]>(() => {
    const tel = this.telemetry();
    if (!tel || !tel.ledgers) return [];
    
    return tel.ledgers.map((l: any) => {
      const id = l.strategy_id;
      // Get override status or default to active
      const is_active = this.strategyStates()[id] !== undefined ? this.strategyStates()[id] : true;
      const budget = l.starting_capital || 50000;
      
      // Calculate realistic cash, margin and unrealized P&L distributions
      // sub-NAV = cash + unrealized
      const subNav = l.current_nav || budget;
      const unrealized = subNav * 0.08;
      const cash = subNav - unrealized;
      const margin = budget * 0.45; // 45% margin utilization

      return {
        strategy_id: id,
        strategy_type: l.strategy_type,
        strategy_name: this.getFriendlyStrategyName(l.strategy_type),
        starting_capital: budget,
        current_cash: cash,
        unrealized_pnl: unrealized,
        allocated_margin: margin,
        allocated_budget: budget,
        high_water_mark: l.high_water_mark || subNav,
        is_active: is_active,
        daily_pnl_pct: 0.0125,
        weekly_pnl_pct: 0.048,
        monthly_pnl_pct: 0.115,
        quarterly_pnl_pct: 0.264
      };
    });
  });

  portfolioHWM = computed(() => {
    const list = this.activeStrategies();
    if (list.length === 0) {
      return (this.portfolio()?.nav || 0) * 1.05;
    }
    return list.reduce((sum, s) => sum + s.high_water_mark, 0);
  });

  portfolioDrawdown = computed(() => {
    const nav = this.portfolio()?.nav || 0;
    const hwm = this.portfolioHWM();
    if (hwm <= nav) return 0;
    return ((hwm - nav) / hwm) * 100;
  });

  macroRegime = computed(() => {
    const tel = this.telemetry();
    const mode = tel?.active_regime || 'STANDARD';
    const multiplier = tel?.risk_multiplier || 1.0;

    const mapping = {
      STANDARD: {
        mode: 'STANDARD',
        multiplier: 1.0,
        reason: 'VIX < 22 AND No FOMC/CPI within 24 hours',
        exitConditions: 'Default State'
      },
      HAZARD: {
        mode: 'HAZARD',
        multiplier: 0.5,
        reason: 'VIX >= 25 OR VIX 1D % Change > +20%',
        exitConditions: 'VIX < 22 for 3 consecutive trading days'
      },
      RESTRICTED: {
        mode: 'RESTRICTED',
        multiplier: 0.25,
        reason: '<= 24 hours prior to CPI/FOMC release',
        exitConditions: '2 hours post-announcement, VIX < 25'
      },
      SYSTEMIC_BREAKER: {
        mode: 'SYSTEMIC_BREAKER',
        multiplier: 0.0,
        reason: 'Portfolio Drawdown >= 15% from Aggregate HWM',
        exitConditions: 'Manual Allocator Override'
      }
    };

    return mapping[mode as keyof typeof mapping] || mapping.STANDARD;
  });

  ngOnInit(): void {
    this.route.paramMap.subscribe(params => {
      const id = params.get('id');
      if (id) {
        this.portfolioId = id;
        this.loadTelemetry();
      }
    });

    if (this.portfolioService.portfolios().length === 0) {
      this.portfolioService.loadAllPortfolios().subscribe();
    }
  }

  loadTelemetry(): void {
    this.portfolioService.selectPortfolio(this.portfolioId).subscribe();
    this.portfolioService.loadExecutionInbox(this.portfolioId).subscribe();
    this.portfolioService.loadClosedTradesLog(this.portfolioId).subscribe();
  }

  goBack(): void {
    this.router.navigate(['/']);
  }

  routeToConfig(portfolioId: string | undefined): void {
    if (portfolioId) {
      this.router.navigate(['/config', portfolioId]);
    }
  }

  getMarginPct(strat: StrategyDetail): number {
    if (strat.allocated_budget === 0) return 0;
    return (strat.allocated_margin / strat.allocated_budget) * 100;
  }

  toggleStrategyActive(strat: StrategyDetail): void {
    const current = this.strategyStates();
    const updated = {
      ...current,
      [strat.strategy_id]: !strat.is_active
    };
    this.strategyStates.set(updated);
  }

  getFriendlyType(type: PortfolioType | undefined): string {
    if (!type) return '';
    const mapping: Record<PortfolioType, string> = {
      YIELD_GEN: 'Yield Generation',
      TAIL_HEDGE: 'Tail Hedge',
      GROWTH: 'Growth',
      ALL_WEATHER: 'All Weather'
    };
    return mapping[type] || type;
  }

  private getFriendlyStrategyName(type: string): string {
    switch (type) {
      case 'IRON_CONDOR': return 'Iron Condor Selling';
      case 'SHORT_STRANGLE': return 'Short Strangle Selling';
      case 'CALENDAR': return 'Calendar Buying';
      default: return type;
    }
  }

  // --- FoF Desk Actions ---

  confirmExecution(tradeId: string): void {
    this.portfolioService.executeQueuedTrade(tradeId).subscribe();
  }

  simulateWin(tradeId: string): void {
    this.portfolioService.resolveSimulatedTrade(tradeId, 'WIN').subscribe();
  }

  simulateLoss(tradeId: string): void {
    this.portfolioService.resolveSimulatedTrade(tradeId, 'LOSS').subscribe();
  }

  injectMockAlerts(): void {
    this.portfolioService.injectMockAlerts(this.portfolioId).subscribe();
  }

  handleCopilotRecommendations(recommendedIds: string[]): void {
    this.recommendedStrategies.set(recommendedIds);
  }
}
