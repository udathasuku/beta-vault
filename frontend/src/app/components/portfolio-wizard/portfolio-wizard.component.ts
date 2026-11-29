import { Component, computed, signal, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormBuilder, FormGroup, ReactiveFormsModule, Validators } from '@angular/forms';
import { Router } from '@angular/router';
import { PortfolioService } from '../../core/services/portfolio.service';
import { PortfolioType, TickerMode } from '../../core/models/portfolio.model';
import { DeskCopilotComponent } from '../desk-copilot/desk-copilot.component';

interface StrategyOption {
  id: string;
  label: string;
  description: string;
  selected: boolean;
}

@Component({
  selector: 'app-portfolio-wizard',
  standalone: true,
  imports: [CommonModule, ReactiveFormsModule, DeskCopilotComponent],
  templateUrl: './portfolio-wizard.component.html',
  styleUrls: ['./portfolio-wizard.component.scss']
})
export class PortfolioWizardComponent {
  private fb = inject(FormBuilder);
  private portfolioService = inject(PortfolioService);
  private router = inject(Router);

  portfolioForm: FormGroup;
  
  // Ticker Logic
  masterTickers = ['AAPL', 'AMZN', 'AMD', 'GOOGL', 'META', 'MSFT', 'MU', 'NVDA', 'QQQ', 'SPY', 'TSLA', 'VIX'];
  tickerSearchInput = signal('');
  isTickerDropdownOpen = signal(false);
  selectedTickers = signal<string[]>([]);
  
  // Selected ticker mode
  tickerMode = signal<TickerMode>('SPECIFIC');

  // Computed for dropdown
  filteredTickers = computed(() => {
    const term = this.tickerSearchInput().toUpperCase();
    if (!term) return this.masterTickers.filter(t => !this.selectedTickers().includes(t));
    return this.masterTickers.filter(t => 
      t.includes(term) && !this.selectedTickers().includes(t)
    );
  });

  // Strategy Logic
  strategies = signal<StrategyOption[]>([
    { id: 'IRON_CONDOR', label: 'Iron Condor', description: 'Neutral volatility contraction. High POP, defined risk wings.', selected: false },
    { id: 'SHORT_PUT', label: 'Short Put', description: 'Directional yield generation. Theta decay and delta drift.', selected: false },
    { id: 'JADE_LIZARD', label: 'Jade Lizard', description: 'Neutral/Bullish. Zero upside risk mathematically guaranteed.', selected: false },
    { id: 'ZEBRA', label: 'The Zebra', description: 'Stock replacement. Zero extrinsic value, pure delta exposure.', selected: false },
    { id: 'RATIO_SPREAD', label: 'Ratio Spread', description: 'High POP structure capitalizing on intense volatility skew.', selected: false },
    { id: 'BROKEN_WING_BUTTERFLY', label: 'Broken Wing Butterfly', description: 'Asymmetric risk tent. Financed for a net credit.', selected: false }
  ]);

  selectedStrategyCount = computed(() => this.strategies().filter(s => s.selected).length);
  
  allocationPerStrategy = computed(() => {
    const budget = this.portfolioForm?.get('total_budget')?.value || 0;
    const count = this.selectedStrategyCount();
    return count > 0 ? (budget / count) : 0;
  });

  // Simulation State
  showSuccessToast = signal(false);
  showErrorToast = signal(false);
  errorMessage = signal('');

  constructor() {
    this.portfolioForm = this.fb.group({
      portfolio_name: ['', Validators.required],
      portfolio_type: ['YIELD_GEN', Validators.required],
      total_budget: [10000, [Validators.required, Validators.min(1000)]],
      execution_mode: ['COPILOT', Validators.required],
      max_bpr_pct: [20, [Validators.required, Validators.min(1), Validators.max(100)]]
    });
  }

  // Ticker Handlers
  onTickerInput(event: Event) {
    const input = (event.target as HTMLInputElement).value;
    this.tickerSearchInput.set(input);
    this.isTickerDropdownOpen.set(true);
  }

  addTicker(ticker: string) {
    const upperTicker = ticker.toUpperCase();
    if (!this.selectedTickers().includes(upperTicker)) {
      this.selectedTickers.update(curr => [...curr, upperTicker]);
    }
    this.tickerSearchInput.set('');
    this.isTickerDropdownOpen.set(false);
  }

  // Allow typed ticker if user presses Enter
  onKeydown(event: KeyboardEvent) {
    if (event.key === 'Enter') {
      event.preventDefault();
      const term = this.tickerSearchInput().trim().toUpperCase();
      if (term && /^[A-Z]{1,5}$/.test(term)) {
        this.addTicker(term);
      }
    }
  }

  isValidTypedTicker(): boolean {
    const term = this.tickerSearchInput().trim().toUpperCase();
    return /^[A-Z]{1,5}$/.test(term) && !this.selectedTickers().includes(term);
  }

  removeTicker(ticker: string) {
    this.selectedTickers.update(curr => curr.filter(t => t !== ticker));
  }

  setTickerMode(mode: TickerMode) {
    this.tickerMode.set(mode);
    if (mode === 'OPEN') {
      this.selectedTickers.set([]);
    }
  }

  // Strategy Handler
  toggleStrategy(id: string) {
    this.strategies.update(strats => 
      strats.map(s => s.id === id ? { ...s, selected: !s.selected } : s)
    );
  }

  onStrategiesRecommended(recommendedIds: string[]) {
    this.strategies.update(strats =>
      strats.map(s => ({
        ...s,
        selected: recommendedIds.includes(s.id)
      }))
    );
  }

  routeBack() {
    this.router.navigate(['/']);
  }

  // Submit
  onSubmit() {
    if (this.portfolioForm.invalid || this.selectedStrategyCount() === 0) return;
    if (this.tickerMode() === 'SPECIFIC' && this.selectedTickers().length === 0) return;

    const formValues = this.portfolioForm.value;
    const allowed_strategies = this.strategies().filter(s => s.selected).map(s => s.id);
    const allowed_tickers = this.tickerMode() === 'OPEN' ? '' : this.selectedTickers().join(',');

    const payload = {
      portfolio_name: formValues.portfolio_name,
      portfolio_type: formValues.portfolio_type as PortfolioType,
      total_budget: formValues.total_budget,
      ticker_mode: this.tickerMode(),
      allowed_tickers,
      allowed_strategies,
      execution_mode: formValues.execution_mode,
      max_bpr_pct: formValues.max_bpr_pct
    };

    this.portfolioService.createNewPortfolio(payload).subscribe({
      next: (portfolioId) => {
        if (portfolioId) {
          this.showSuccessToast.set(true);
          this.showErrorToast.set(false);
          
          // Reset form on success
          setTimeout(() => {
            this.portfolioForm.reset({
              portfolio_name: '',
              portfolio_type: 'YIELD_GEN',
              total_budget: 10000,
              execution_mode: 'COPILOT',
              max_bpr_pct: 20
            });
            this.selectedTickers.set([]);
            this.strategies.update(strats => strats.map(s => ({...s, selected: false})));
            this.tickerMode.set('SPECIFIC');
            setTimeout(() => this.showSuccessToast.set(false), 5000);
          }, 1500);
        } else {
          this.errorMessage.set('Could not create portfolio. Verify the name is unique.');
          this.showErrorToast.set(true);
        }
      },
      error: (err) => {
        this.errorMessage.set(err?.message || 'A network error occurred.');
        this.showErrorToast.set(true);
      }
    });
  }
}
