import { HttpClient } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { Observable, catchError, map, of, tap } from 'rxjs';
import { environment } from '../../../environments/environment';
import { AuthResponse, BackendHealthResponse, LoginRequest, UserProfile, UserRole } from '../models';

const TOKEN_KEY = 'attendance_jwt_token';
const USER_KEY = 'attendance_current_user';

@Injectable({
  providedIn: 'root'
})
export class AuthService {
  private http = inject(HttpClient);
  private apiUrl = environment.apiUrl;

  // Modern Angular Signals for reactive state
  private tokenSignal = signal<string | null>(this.getStoredToken());
  private currentUserSignal = signal<UserProfile | null>(this.getStoredUser());
  private isOnlineSignal = signal<boolean>(true);

  // Public readonly computed signals
  readonly token = this.tokenSignal.asReadonly();
  readonly currentUser = this.currentUserSignal.asReadonly();
  readonly isAuthenticated = computed(() => !!this.tokenSignal());
  readonly userRole = computed<UserRole | null>(() => this.currentUserSignal()?.role || null);
  readonly isOnline = this.isOnlineSignal.asReadonly();

  getToken(): string | null {
    return this.tokenSignal();
  }

  login(credentials: LoginRequest): Observable<AuthResponse> {
    return this.http.post<AuthResponse>(`${this.apiUrl}/auth/login`, credentials).pipe(
      tap((res) => {
        if (res && res.access_token) {
          this.setSession(res.access_token, res.user);
        }
      })
    );
  }

  logout(): void {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    this.tokenSignal.set(null);
    this.currentUserSignal.set(null);
  }

  checkHealth(): Observable<BackendHealthResponse> {
    const healthUrl = environment.production ? '/health' : `${environment.apiUrl.replace('/api/v1', '')}/health`;
    return this.http.get<BackendHealthResponse>(healthUrl).pipe(
      tap(() => this.isOnlineSignal.set(true)),
      catchError((err) => {
        this.isOnlineSignal.set(false);
        return of({ status: 'offline', mode: 'unknown' });
      })
    );
  }

  fetchProfile(): Observable<UserProfile | null> {
    return this.http.get<UserProfile>(`${this.apiUrl}/auth/me`).pipe(
      tap((profile) => {
        this.currentUserSignal.set(profile);
        localStorage.setItem(USER_KEY, JSON.stringify(profile));
      }),
      catchError(() => of(null))
    );
  }

  private setSession(token: string, user: UserProfile): void {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, JSON.stringify(user));
    this.tokenSignal.set(token);
    this.currentUserSignal.set(user);
  }

  private getStoredToken(): string | null {
    try {
      return localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  }

  private getStoredUser(): UserProfile | null {
    try {
      const data = localStorage.getItem(USER_KEY);
      return data ? JSON.parse(data) : null;
    } catch {
      return null;
    }
  }
}
