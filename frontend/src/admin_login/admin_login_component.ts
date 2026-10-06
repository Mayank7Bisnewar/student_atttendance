import { CommonModule } from '@angular/common';
import { Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Router } from '@angular/router';
import { AuthService } from '../app/core/services/auth.service';
import { AdminPanel } from '../admin_panel/admin_panel_component';

@Component({
  selector: 'admin',
  standalone: true,
  templateUrl: './admin_login_component.html',
  styleUrl: './admin_login_component.scss',
  imports: [CommonModule, FormsModule, AdminPanel]
})
export class AdminLogin implements OnInit {
  private authService = inject(AuthService);
  private router = inject(Router);

  id = '';
  password = '';
  loading = false;
  errorMessage = '';
  backendStatus = 'Checking...';
  backendOnline = false;

  adminlog = false;
  teacherlog = false;
  studentlog = false;

  userRole: string | null = null;
  userName = '';

  ngOnInit(): void {
    this.checkHealth();
  }

  checkHealth(): void {
    this.authService.checkHealth().subscribe({
      next: (res) => {
        this.backendOnline = res.status === 'ok';
        this.backendStatus = this.backendOnline ? `Connected (${res.mode} mode)` : 'Backend Offline';
      },
      error: () => {
        this.backendOnline = false;
        this.backendStatus = 'Backend Offline (FastAPI not reachable)';
      }
    });
  }

  fillDemo(role: 'admin' | 'teacher' | 'student'): void {
    this.errorMessage = '';
    if (role === 'admin') {
      this.id = 'admin@attendance.edu';
      this.password = 'admin123';
    } else if (role === 'teacher') {
      this.id = 'teacher@attendance.edu';
      this.password = 'teacher123';
    } else {
      this.id = 'student@attendance.edu';
      this.password = 'student123';
    }
  }

  login(): void {
    this.errorMessage = '';
    if (!this.id.trim() || !this.password.trim()) {
      this.errorMessage = 'Please enter both ID/Email and Password.';
      return;
    }

    this.loading = true;
    this.authService.login({ email: this.id.trim(), password: this.password }).subscribe({
      next: (res) => {
        this.loading = false;
        this.userRole = res.user.role;
        this.userName = res.user.name;

        if (res.user.role === 'admin') {
          this.adminlog = true;
        } else if (res.user.role === 'teacher') {
          this.teacherlog = true;
        } else {
          this.studentlog = true;
        }
      },
      error: (err) => {
        this.loading = false;
        this.errorMessage = err.message || 'Invalid credentials or backend unreachable.';
      }
    });
  }

  handleExit(): void {
    this.authService.logout();
    this.adminlog = false;
    this.teacherlog = false;
    this.studentlog = false;
    this.id = '';
    this.password = '';
    this.userRole = null;
    this.userName = '';
  }
}