import {
  ChangeDetectorRef,
  Component,
  OnInit,
  inject,
  signal,
} from '@angular/core';
import { AdminPanel } from '../admin_panel/admin_panel_component';
import { HodPanel } from '../hod_panel/hod_panel_component';
import { TeacherPanel } from '../teacher_panel/teacher_panel_component';
import { StudentPanel } from '../student_panel/student_panel_component';
import {
  AuthApiError,
  Account,
  FirebaseAuthService,
} from '../app/firebase_auth.service';

@Component({
  selector: 'admin',
  standalone: true,
  templateUrl: 'admin_login_component.html',
  styleUrl: 'admin_login_component.scss',
  imports: [AdminPanel, HodPanel, TeacherPanel, StudentPanel],
})
export class AdminLogin implements OnInit {
  private readonly auth = inject(FirebaseAuthService);
  private readonly changeDetector = inject(ChangeDetectorRef);

  account = signal<Account | null>(null);
  registrationRequired = signal(false);
  busy = signal(false);
  error = signal('');

  async ngOnInit(): Promise<void> {
    try {
      await this.auth.completeRedirectSignIn();
      if (await this.auth.currentUser()) {
        await this.loadAccount();
      }
    } catch (error) {
      this.error.set(this.message(error));
    }
  }

  async login(): Promise<void> {
    this.busy.set(true);
    this.error.set('');
    try {
      await this.auth.signInWithGoogle();
      await this.loadAccount();
    } catch (error) {
      this.error.set(this.message(error));
    } finally {
      this.busy.set(false);
    }
  }

  async handleExit(): Promise<void> {
    try {
      await this.auth.signOut();
      this.account.set(null);
      this.registrationRequired.set(false);
    } catch (error) {
      this.error.set(this.message(error));
    }
  }

  private async loadAccount(): Promise<void> {
    try {
      this.account.set(await this.auth.session());
      this.registrationRequired.set(false);
      this.changeDetector.detectChanges();
    } catch (error) {
      if (error instanceof AuthApiError && error.status === 404) {
        this.registrationRequired.set(true);
        this.account.set(null);
        this.changeDetector.detectChanges();
        return;
      }
      throw error;
    }
  }

  private message(error: unknown): string {
    return error instanceof Error ? error.message : 'Sign-in failed.';
  }
}