import { Component, OnInit, inject, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  Account,
  CameraAccount,
  FirebaseAuthService,
} from '../app/firebase_auth.service';

@Component({
  selector: 'camera_management',
  standalone: true,
  imports: [FormsModule],
  templateUrl: 'camera_management_component.html',
  styleUrl: 'camera_management_component.scss',
})
export class CameraManagement implements OnInit {
  private readonly auth = inject(FirebaseAuthService);

  onBack = output<void>();
  onExit = output<void>();
  account: Account | null = null;
  cameras: CameraAccount[] = [];
  name = '';
  location = '';
  source = '0';
  department = '';
  className = '';
  semester = '';
  error = '';
  notice = '';

  async ngOnInit(): Promise<void> {
    try {
      this.account = await this.auth.session();
      this.department = this.account.department ?? '';
      this.cameras = await this.auth.listCameras();
    } catch (error) {
      this.showError(error);
    }
  }

  async save(): Promise<void> {
    this.error = '';
    this.notice = '';
    if (
      !this.name.trim() ||
      !this.location.trim() ||
      !this.department.trim() ||
      !this.className.trim() ||
      !this.semester.trim() ||
      !this.source.trim()
    ) {
      this.error = 'Complete all camera and class mapping fields.';
      return;
    }

    try {
      const camera = await this.auth.createCamera({
        name: this.name.trim(),
        location: this.location.trim(),
        source: this.source.trim(),
        status: 'offline',
        department: this.department.trim(),
        class_name: this.className.trim(),
        semester: this.semester.trim(),
      });
      this.cameras = [camera, ...this.cameras];
      this.name = '';
      this.location = '';
      this.source = '0';
      this.className = '';
      this.semester = '';
      this.notice = 'Camera mapping saved.';
    } catch (error) {
      this.showError(error);
    }
  }

  async remove(camera: CameraAccount): Promise<void> {
    this.error = '';
    this.notice = '';
    try {
      await this.auth.deleteCamera(camera.id);
      this.cameras = this.cameras.filter((item) => item.id !== camera.id);
      this.notice = 'Camera mapping removed.';
    } catch (error) {
      this.showError(error);
    }
  }

  back(): void {
    this.onBack.emit();
  }

  exit(): void {
    this.onExit.emit();
  }

  private showError(error: unknown): void {
    this.error =
      error instanceof Error ? error.message : 'Camera management request failed.';
  }
}
