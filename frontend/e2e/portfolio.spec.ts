import { test, expect } from '@playwright/test';

test.describe('BetaVault Portfolio E2E Test Suite', () => {
  
  test.beforeEach(async ({ page }) => {
    // Intercept JSON-RPC API calls to mock the backend responses
    await page.route('**/api/rpc', async (route) => {
      const request = route.request();
      if (request.method() !== 'POST') {
        return route.continue();
      }
      
      const body = request.postDataJSON();
      const method = body?.method;
      const params = body?.params || {};
      const id = body?.id || 1;

      if (method === 'get_all_portfolios_summary') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            jsonrpc: '2.0',
            result: {
              status: 'SUCCESS',
              portfolios: [
                {
                  portfolio_id: 'yield-gen-portfolio',
                  portfolio_name: 'Yield Generation Portfolio',
                  portfolio_type: 'YIELD_GEN',
                  total_budget: 100000.0,
                  current_nav: 105000.0,
                  total_gain_usd: 5000.0,
                  total_gain_pct: 5.0
                },
                {
                  portfolio_id: 'growth-portfolio',
                  portfolio_name: 'Aggressive Growth Portfolio',
                  portfolio_type: 'GROWTH',
                  total_budget: 200000.0,
                  current_nav: 190000.0,
                  total_gain_usd: -10000.0,
                  total_gain_pct: -5.0
                }
              ]
            },
            id
          })
        });
      } else if (method === 'get_betavault_telemetry') {
        // Vary mock telemetry depending on which portfolio is requested to cover different regimes
        const isGrowth = params.portfolio_id === 'growth-portfolio';
        const regime = isGrowth ? 'HAZARD' : 'STANDARD';
        
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            jsonrpc: '2.0',
            result: {
              status: 'SUCCESS',
              system_status: regime,
              active_regime: regime,
              sofr_rate: isGrowth ? 5.0 : 5.3,
              execution_mode: 'COPILOT',
              max_bpr_per_trade_pct: 0.15,
              max_portfolio_beta: 400.0,
              ledgers: [
                {
                  strategy_id: 'strat-1',
                  strategy_type: 'IRON_CONDOR',
                  starting_capital: 40000.0,
                  current_nav: 42000.0,
                  high_water_mark: 43000.0,
                  volatility_reserve_pct: 20.0
                },
                {
                  strategy_id: 'strat-2',
                  strategy_type: 'SHORT_STRANGLE',
                  starting_capital: 50000.0,
                  current_nav: 53000.0,
                  high_water_mark: 54000.0,
                  volatility_reserve_pct: 25.0
                }
              ],
              equity_curve: [
                { record_date: '2026-06-15', global_nav: 90000.0 },
                { record_date: '2026-06-16', global_nav: 92000.0 },
                { record_date: '2026-06-17', global_nav: 94000.0 },
                { record_date: '2026-06-18', global_nav: 95000.0 }
              ]
            },
            id
          })
        });
      } else if (method === 'save_portfolio_configuration') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            jsonrpc: '2.0',
            result: {
              status: 'SUCCESS',
              message: 'Portfolio parameters securely committed.'
            },
            id
          })
        });
      } else if (method === 'get_execution_inbox') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            jsonrpc: '2.0',
            result: {
              status: 'SUCCESS',
              inbox: [
                {
                  trade_id: 'trade-mock-1',
                  portfolio_id: params.portfolio_id,
                  strategy_type: 'IRON_CONDOR',
                  ticker: 'AAPL',
                  buying_power_reduction: 2000.0,
                  premium_collected: 400.0,
                  cherry_pick_score: 0.24,
                  execution_status: 'PENDING_REVIEW',
                  payload_json: {},
                  created_at: '2026-06-20T20:00:00Z'
                },
                {
                  trade_id: 'trade-mock-2',
                  portfolio_id: params.portfolio_id,
                  strategy_type: 'SHORT_STRANGLE',
                  ticker: 'NVDA',
                  buying_power_reduction: 5000.0,
                  premium_collected: 1500.0,
                  cherry_pick_score: 0.3,
                  execution_status: 'EXECUTED',
                  payload_json: {},
                  created_at: '2026-06-20T20:05:00Z'
                }
              ]
            },
            id
          })
        });
      } else if (method === 'get_closed_trades_log') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            jsonrpc: '2.0',
            result: {
              status: 'SUCCESS',
              closed_trades: [
                {
                  trade_id: 'trade-closed-1',
                  portfolio_id: params.portfolio_id,
                  strategy_type: 'IRON_CONDOR',
                  ticker: 'AAPL',
                  realized_pnl: 1000.0,
                  is_win: 1,
                  closed_at: '2026-06-20T19:50:00Z'
                }
              ]
            },
            id
          })
        });
      } else if (method === 'execute_queued_trade' || method === 'resolve_simulated_trade' || method === 'inject_mock_alerts') {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            jsonrpc: '2.0',
            result: {
              status: 'SUCCESS',
              message: 'Action completed.'
            },
            id
          })
        });
      } else {
        await route.fulfill({
          status: 404,
          body: 'Not Found'
        });
      }
    });
  });

  // --- 1. Landing Page Directory Layout Toggling & Filters ---
  test('should toggle between grid and list views and filter portfolios', async ({ page }) => {
    await page.goto('/');

    // Verify Grid View (Default) is shown
    await expect(page.locator('.portfolios-grid')).toBeVisible();
    await expect(page.locator('.portfolios-list-container')).not.toBeVisible();
    await expect(page.locator('.portfolio-card')).toHaveCount(2);

    // Toggle to List View
    await page.getByTitle('List View').click();

    // Verify List View is shown and grid is hidden
    await expect(page.locator('.portfolios-list-container')).toBeVisible();
    await expect(page.locator('.portfolios-grid')).not.toBeVisible();
    await expect(page.locator('.portfolios-view-wrapper')).toHaveClass(/list-layout/);
    await expect(page.locator('.portfolios-table tbody tr')).toHaveCount(2);

    // Toggle back to Grid View
    await page.getByTitle('Grid View').click();
    await expect(page.locator('.portfolios-grid')).toBeVisible();
    await expect(page.locator('.portfolios-list-container')).not.toBeVisible();

    // Search input filtering
    const searchInput = page.locator('input[placeholder="Search portfolios or strategies..."]');
    await searchInput.fill('Yield');
    await expect(page.locator('.portfolio-card')).toHaveCount(1);
    await expect(page.locator('.portfolio-card .portfolio-name')).toHaveText('Yield Generation Portfolio');

    // Reset search
    await searchInput.fill('');
    await expect(page.locator('.portfolio-card')).toHaveCount(2);

    // Type filter select dropdown
    const selectFilter = page.locator('.custom-select-wrapper select');
    await selectFilter.selectOption('GROWTH');
    await expect(page.locator('.portfolio-card')).toHaveCount(1);
    await expect(page.locator('.portfolio-card .portfolio-name')).toHaveText('Aggressive Growth Portfolio');
  });

  // --- 2. Routing Flows ---
  test('should navigate to detail page and config page and back', async ({ page }) => {
    await page.goto('/');

    // Navigate to Detail Page of Yield Generation Portfolio
    const yieldGenCard = page.locator('.portfolio-card').filter({ hasText: 'Yield Generation Portfolio' });
    await yieldGenCard.locator('button:has-text("View Details")').click();

    // Verify URL and Detail Page elements
    await expect(page).toHaveURL(/\/detail\/yield-gen-portfolio$/);
    await expect(page.locator('h2')).toHaveText('Yield Generation Portfolio');
    await expect(page.locator('.leaderboard-section')).toBeVisible();
    await expect(page.locator('.chart-section')).toBeVisible();

    // Click Back to Directory
    await page.locator('button:has-text("Back to Directory")').click();
    await expect(page).toHaveURL(/\/$/);

    // Navigate to Config Page of Yield Generation Portfolio
    const configButton = page.locator('.portfolio-card').filter({ hasText: 'Yield Generation Portfolio' }).locator('button[title="Configure Rules"]');
    await configButton.click();

    // Verify URL and Config Page elements
    await expect(page).toHaveURL(/\/config\/yield-gen-portfolio$/);
    await expect(page.locator('.config-title-area h2')).toHaveText('Configure Portfolio: Yield Generation Portfolio');

    // Click Back to Directory
    await page.locator('button:has-text("Back to Directory")').click();
    await expect(page).toHaveURL(/\/$/);
  });

  // --- 3. Performance Page Render Checks ---
  test('should render corporate metrics, strategy cards, and correct macro regime overlays', async ({ page }) => {
    // Navigate to Yield Generation Portfolio (mocked as STANDARD regime)
    await page.goto('/detail/yield-gen-portfolio');

    // Verify Corporate Metric Strip values
    await expect(page.locator('.corporate-metric-strip .metric-box').nth(0).locator('.nav-number')).toHaveText('$105,000.00'); // Global NAV
    await expect(page.locator('.corporate-metric-strip .metric-box').nth(1).locator('.nav-number')).toHaveText('+$5,000.00'); // Realized P&L
    
    // Verify Macro Regime Overlay displays STANDARD status
    const regimeOverlay = page.locator('.macro-regime-overlay');
    await expect(regimeOverlay).toHaveClass(/mode-standard/);
    await expect(regimeOverlay.locator('.indicator-pill')).toHaveText('STANDARD REGIME');
    await expect(regimeOverlay.locator('.mult-val')).toHaveText('1x');

    // Verify Strategy Leaderboard cards are rendered
    const strategyCards = page.locator('.strategy-card');
    await expect(strategyCards).toHaveCount(2);
    
    // Verify first strategy: Iron Condor
    const condorCard = strategyCards.nth(0);
    await expect(condorCard.locator('h4')).toHaveText('Iron Condor Selling');
    await expect(condorCard.locator('.strat-type-pill')).toHaveText('IRON_CONDOR');
    
    // Verify second strategy: Short Strangle
    const strangleCard = strategyCards.nth(1);
    await expect(strangleCard.locator('h4')).toHaveText('Short Strangle Selling');
    await expect(strangleCard.locator('.strat-type-pill')).toHaveText('SHORT_STRANGLE');

    // Now navigate to Aggressive Growth Portfolio (mocked as HAZARD regime)
    await page.goto('/detail/growth-portfolio');

    // Verify Corporate Metric Strip values for growth
    await expect(page.locator('.corporate-metric-strip .metric-box').nth(0).locator('.nav-number')).toHaveText('$190,000.00');
    await expect(page.locator('.corporate-metric-strip .metric-box').nth(1).locator('.nav-number')).toHaveText('-$10,000.00');

    // Verify HAZARD regime displays
    const growthRegimeOverlay = page.locator('.macro-regime-overlay');
    await expect(growthRegimeOverlay).toHaveClass(/mode-hazard/);
    await expect(growthRegimeOverlay.locator('.indicator-pill')).toHaveText('HAZARD REGIME');
    await expect(growthRegimeOverlay.locator('.mult-val')).toHaveText('0.5x');
  });

  // --- 4. Configuration Panel Flows & Validations ---
  test('should validate budget inputs, show dirty states, support ticker whitelists, and enforce weight scale math', async ({ page }) => {
    await page.goto('/config/yield-gen-portfolio');

    // -- A. Budget Validation & Save Disable --
    const budgetInput = page.locator('input[type="number"]').first();
    await budgetInput.fill('0');
    
    const saveButton = page.locator('button:has-text("Save Configurations")');
    await expect(saveButton).toBeDisabled();

    // Restore budget to normal, form goes dirty
    await budgetInput.fill('120000');
    await expect(saveButton).toBeEnabled();

    // Verify Sticky Footer dirty warning is visible
    await expect(page.locator('.sticky-footer .dirty-warning')).toBeVisible();

    // Click Discard and verify form resets to clean state
    await page.locator('button:has-text("Discard")').click();
    await expect(page.locator('.sticky-footer .clean-state')).toBeVisible();
    await expect(budgetInput).toHaveValue('100000');

    // -- B. Reserve Cash Buffer Slider --
    const reserveSlider = page.locator('.form-group:has-text("Reserve Cash Buffer") input[type="range"]');
    await reserveSlider.evaluate((el: HTMLInputElement) => {
      el.value = '20';
      el.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await expect(page.locator('.form-group:has-text("Reserve Cash Buffer") .slider-value')).toHaveText('20%');

    // -- C. Single vs Multi-Strategy mode toggling --
    const singleButton = page.locator('.btn-toggle-mode', { hasText: 'Single' });
    const multiButton = page.locator('.btn-toggle-mode', { hasText: 'Multi-Strategy' });

    // Switch to Single Mode
    await singleButton.click();
    await expect(page.locator('label:has-text("Select Active Strategy")')).toBeVisible();
    await expect(page.locator('.sliders-stack')).not.toBeVisible();

    // Switch back to Multi Mode
    await multiButton.click();
    await expect(page.locator('.sliders-stack')).toBeVisible();
    await expect(page.locator('.weight-total-footer')).toHaveText(/Total Weights Sum: 100%/);

    // -- D. Lock-and-Scale Weight Slider Math --
    const condorRow = page.locator('.strategy-slider-row', { hasText: 'Iron Condor Selling' });
    const strangleRow = page.locator('.strategy-slider-row', { hasText: 'Short Strangle Selling' });
    const calendarRow = page.locator('.strategy-slider-row', { hasText: 'Calendar Buying' });

    // Lock Iron Condor Selling weight (default 40%)
    await condorRow.locator('.btn-lock').click();
    await expect(condorRow.locator('input[type="range"]')).toBeDisabled();

    // Drag/Adjust Short Strangle Selling weight from 40% to 50%
    const strangleSlider = strangleRow.locator('input[type="range"]');
    await strangleSlider.evaluate((el: HTMLInputElement) => {
      el.value = '50';
      el.dispatchEvent(new Event('input', { bubbles: true }));
    });

    // Iron Condor (locked) stays 40%. Short Strangle goes to 50%.
    // Calendar Buying (unlocked) scales down to 10% (from 20%) to keep sum = 100%.
    await expect(condorRow.locator('.slider-percentage')).toHaveText('40%');
    await expect(strangleRow.locator('.slider-percentage')).toHaveText('50%');
    await expect(calendarRow.locator('.slider-percentage')).toHaveText('10%');
    await expect(page.locator('.weight-total-footer')).not.toHaveClass(/invalid/);

    // -- E. Validation Banner: weights exceeding 100% --
    // Force weight of Short Strangle Selling to 90%. Since Iron Condor is locked at 40%, 
    // the remaining unlocked (Calendar Buying) hits 0% limit, leaving total sum at 130%.
    await strangleSlider.evaluate((el: HTMLInputElement) => {
      el.value = '90';
      el.dispatchEvent(new Event('input', { bubbles: true }));
    });

    await expect(condorRow.locator('.slider-percentage')).toHaveText('40%');
    await expect(strangleRow.locator('.slider-percentage')).toHaveText('90%');
    await expect(calendarRow.locator('.slider-percentage')).toHaveText('0%');
    await expect(page.locator('.weight-total-footer')).toHaveClass(/invalid/);
    await expect(page.locator('.sum-error-hint')).toHaveText(/Weights must sum to exactly 100%./);

    // -- F. Ticker Whitelist --
    const tickerSelect = page.locator('select:has(option[value="SPECIFIC"])');
    await tickerSelect.selectOption('SPECIFIC');

    const tickerInput = page.locator('input[placeholder*="Add Symbol"]');
    await tickerInput.fill('NVDA');
    await page.locator('button:has-text("Add Symbol")').click();

    // Verify NVDA chip is added
    await expect(page.locator('.ticker-chip', { hasText: 'NVDA' })).toBeVisible();
    
    // Verify removal of a chip
    await page.locator('.ticker-chip', { hasText: 'NVDA' }).locator('.remove-chip').click();
    await expect(page.locator('.ticker-chip', { hasText: 'NVDA' })).not.toBeVisible();
  });

  // --- 5. Fund-of-Funds Governance E2E Flows ---
  test('should support FoF governance settings, mock injections, manual approvals, and win/loss resolution', async ({ page }) => {
    // 1. Navigate to Config page to verify FoF settings render & save
    await page.goto('/config/yield-gen-portfolio');
    await expect(page.locator('label:has-text("Sub-Desk Execution Mode")')).toBeVisible();
    
    const modeSelect = page.locator('select').filter({ hasText: /CIO Manual/ }); // select execution mode
    await modeSelect.selectOption('AUTOPILOT');
    
    const maxBprInput = page.locator('input[placeholder="15"]');
    await maxBprInput.fill('20');
    
    const maxBetaInput = page.locator('input[placeholder="400"]');
    await maxBetaInput.fill('500');
    
    const saveButton = page.locator('button:has-text("Save Configurations")');
    await expect(saveButton).toBeEnabled();
    await saveButton.click();
    await expect(page.locator('.sticky-footer .clean-state')).toBeVisible();

    // 2. Navigate to Detail page to verify FoF tables & actions
    await page.goto('/detail/yield-gen-portfolio');
    await expect(page.locator('h3:has-text("FoF Desk Execution Inbox")')).toBeVisible();
    await expect(page.locator('h3:has-text("FoF Desk Closed Trades Log")')).toBeVisible();
    
    // Verify initial table loads
    await expect(page.locator('.cyber-table').nth(0).locator('tbody tr')).toHaveCount(2); // Inbox: 2 rows
    await expect(page.locator('.cyber-table').nth(1).locator('tbody tr')).toHaveCount(1); // Closed: 1 row
    
    // Test Inject Mock Alerts
    const injectBtn = page.locator('button:has-text("Inject Mock Alerts")');
    await expect(injectBtn).toBeVisible();
    await injectBtn.click();
    
    // Test Execute queued trade
    const executeBtn = page.locator('button:has-text("Execute")').first();
    await expect(executeBtn).toBeVisible();
    await executeBtn.click();
    
    // Test Win/Loss simulation buttons
    const winBtn = page.locator('button:has-text("Win (+50%)")').first();
    const lossBtn = page.locator('button:has-text("Loss (-100%)")').first();
    await expect(winBtn).toBeVisible();
    await expect(lossBtn).toBeVisible();
    
    await winBtn.click();
  });
});
