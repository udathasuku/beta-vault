import { Component, OnInit, signal, computed, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { PortfolioService } from '../../core/services/portfolio.service';
import { PortfolioType } from '../../core/models/portfolio.model';

@Component({
  selector: 'app-portfolio-directory',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './portfolio-directory.component.html',
  styleUrls: ['./portfolio-directory.component.scss']
})
export class PortfolioDirectoryComponent implements OnInit {
  private portfolioService = inject(PortfolioService);
  private router = inject(Router);

  // Layout and filter states
  isListView = false;
  searchTerm = signal<string>('');
  selectedFilter = signal<string>('ALL');

  // Hardcoded or fetched system state variables
  breakerActive = computed(() => this.portfolioService.systemStatus() === 'ACTIVE');
  activeRegime = computed(() => this.portfolioService.systemStatus() === 'ACTIVE' ? 'STANDARD' : 'SYSTEMIC_BREAKER');
  riskMultiplier = computed(() => this.portfolioService.systemStatus() === 'ACTIVE' ? 1.0 : 0.0);

  // Signals bound from the global service
  portfolios = this.portfolioService.portfolios;
  totalNAV = this.portfolioService.totalNAV;
  totalBudget = this.portfolioService.totalBudget;
  aggregateGain = this.portfolioService.aggregateGain;
  aggregateGainPct = this.portfolioService.aggregateGainPct;

  // Computed state derivations
  totalPortfoliosCount = computed(() => this.portfolios().length);

  activeStrategiesCount = computed(() => {
    return this.portfolios().reduce((acc, p) => {
      const list = this.splitStrategies(p.strategies);
      return acc + (list[0] === '' ? 0 : list.length);
    }, 0);
  });

  filteredPortfolios = computed(() => {
    const list = this.portfolios();
    const term = this.searchTerm().trim().toLowerCase();
    const filter = this.selectedFilter();

    return list.filter(p => {
      const matchesSearch = p.name.toLowerCase().includes(term) ||
        p.type.toLowerCase().includes(term) ||
        p.strategies.toLowerCase().includes(term);

      const matchesFilter = filter === 'ALL' || p.type === filter;

      return matchesSearch && matchesFilter;
    });
  });

  // Create Portfolio Modal state and form bindings
  showCreateModal = signal<boolean>(false);
  newPortfolioName = '';
  newPortfolioType: PortfolioType = 'YIELD_GEN';
  newPortfolioBudget = 100000;
  newTickerMode: 'SPECIFIC' | 'CATEGORIES' | 'OPEN' = 'OPEN';
  newAllowedTickers = '';

  ngOnInit(): void {
    // Clear selection state and fetch portfolios
    this.portfolioService.clearSelection();
    this.portfolioService.loadAllPortfolios().subscribe();
  }

  openCreateModal(): void {
    this.router.navigate(['/wizard']);
  }

  closeCreateModal(): void {
    this.showCreateModal.set(false);
  }

  onCreatePortfolio(): void {
    if (!this.newPortfolioName.trim() || this.newPortfolioBudget <= 0) {
      alert('Please provide a valid portfolio name and budget.');
      return;
    }

    this.portfolioService.createPortfolio({
      portfolio_name: this.newPortfolioName,
      portfolio_type: this.newPortfolioType,
      total_budget: this.newPortfolioBudget,
      ticker_mode: this.newTickerMode,
      allowed_tickers: this.newAllowedTickers,
      allowed_categories: ''
    }).subscribe(id => {
      if (id) {
        this.closeCreateModal();
      } else {
        alert('Failed to create portfolio. Name must be unique.');
      }
    });
  }

  onSearchChange(event: Event): void {
    const value = (event.target as HTMLInputElement).value;
    this.searchTerm.set(value);
  }

  onFilterChange(event: Event): void {
    const value = (event.target as HTMLSelectElement).value;
    this.selectedFilter.set(value);
  }

  toggleView(listView: boolean): void {
    this.isListView = listView;
  }

  routeToDetail(portfolioId: string): void {
    this.router.navigate(['/detail', portfolioId]);
  }

  routeToConfig(portfolioId: string): void {
    this.router.navigate(['/config', portfolioId]);
  }

  getFriendlyType(type: PortfolioType): string {
    const mapping: Record<PortfolioType, string> = {
      YIELD_GEN: 'Yield Generation',
      TAIL_HEDGE: 'Tail Hedge',
      GROWTH: 'Growth',
      ALL_WEATHER: 'All Weather'
    };
    return mapping[type] || type;
  }

  splitStrategies(strategies: string): string[] {
    if (!strategies) return [];
    return strategies.split(',').map(s => s.trim());
  }

  getRegimeClass(regime: string): string {
    switch (regime) {
      case 'STANDARD':
        return 'status-standard';
      case 'HAZARD':
        return 'status-hazard';
      case 'RESTRICTED':
        return 'status-restricted';
      case 'SYSTEMIC_BREAKER':
        return 'status-breaker';
      default:
        return 'status-standard';
    }
  }
}
