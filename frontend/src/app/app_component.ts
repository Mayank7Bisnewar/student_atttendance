import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { RouterLink, RouterOutlet } from '@angular/router';
import { FirebaseAuthService } from './firebase_auth.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [RouterLink, RouterOutlet],
  templateUrl: './app_component.html',
  styleUrl: './app_component.scss'
})
export class AppComponent implements OnInit, OnDestroy {
  title = 'classproject';
  accountEmail = signal<string | null>(null);
  nightMode = signal(false);

  private readonly auth = inject(FirebaseAuthService);
  private stopWatchingUser: (() => void) | null = null;

  ngOnInit(): void {
    this.applyNightMode(localStorage.getItem('attendance-theme') === 'dark');
    this.stopWatchingUser = this.auth.watchCurrentUser((user) => {
      this.accountEmail.set(user?.email ?? null);
    });
  }

  ngOnDestroy(): void {
    this.stopWatchingUser?.();
  }

  toggleNightMode(): void {
    this.applyNightMode(!this.nightMode());
  }

  private applyNightMode(enabled: boolean): void {
    this.nightMode.set(enabled);
    document.documentElement.dataset['theme'] = enabled ? 'dark' : 'light';
    localStorage.setItem('attendance-theme', enabled ? 'dark' : 'light');
  }
}