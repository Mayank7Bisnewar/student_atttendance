import { Routes } from '@angular/router';
import { AdminLogin } from './admin_login/admin_login_component';

export const routes: Routes = [
  { path: '', redirectTo: 'login', pathMatch: 'full' },
  { path: 'login', component: AdminLogin },
  { path: '**', redirectTo: 'login' },
];