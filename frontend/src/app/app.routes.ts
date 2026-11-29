import { Routes } from '@angular/router';

export const routes: Routes = [
  {
    path: '',
    loadComponent: () => import('./components/portfolio-directory/portfolio-directory.component')
      .then(m => m.PortfolioDirectoryComponent)
  },
  {
    path: 'detail/:id',
    loadComponent: () => import('./components/portfolio-detail/portfolio-detail.component')
      .then(m => m.PortfolioDetailComponent)
  },
  {
    path: 'config/:id',
    loadComponent: () => import('./components/portfolio-config/portfolio-config.component')
      .then(m => m.PortfolioConfigComponent)
  },
  {
    path: 'wizard',
    loadComponent: () => import('./components/portfolio-wizard/portfolio-wizard.component')
      .then(m => m.PortfolioWizardComponent)
  },
  {
    path: '**',
    redirectTo: ''
  }
];
