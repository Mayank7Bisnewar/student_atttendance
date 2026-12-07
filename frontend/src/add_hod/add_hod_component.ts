import { ChangeDetectorRef, Component, OnInit, inject, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FirebaseAuthService, HodAccount } from '../app/firebase_auth.service';

@Component({
  selector: 'add_hod',
  standalone: true,
  imports: [FormsModule],
  templateUrl: 'add_hod_component.html',
  styleUrl: 'add_hod_component.scss',
})
export class AddHod implements OnInit {
  private readonly auth = inject(FirebaseAuthService);
  private readonly changeDetector = inject(ChangeDetectorRef);

  onBack = output<void>();
  onExit = output<void>();
  name = '';
  email = '';
  department = '';
  editingId: string | null = null;
  hods: HodAccount[] = [];
  error = '';

  async ngOnInit(): Promise<void> {
    try {
      this.hods = await this.auth.listHods();
    } catch (error) {
      this.showError(error);
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  async save(): Promise<void> {
    this.error = '';
    try {
      const profile = {
        name: this.name.trim(),
        email: this.email.trim(),
        department: this.department.trim(),
      };
      const hod = this.editingId
        ? await this.auth.updateHod(this.editingId, profile)
        : await this.auth.createHod(profile);
      this.hods = [hod, ...this.hods.filter((item) => item.id !== hod.id)];
      this.clear();
    } catch (error) {
      this.showError(error);
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  edit(hod: HodAccount): void {
    this.editingId = hod.id;
    this.name = hod.name;
    this.email = hod.email;
    this.department = hod.department;
  }

  async delete(hod: HodAccount): Promise<void> {
    if (!confirm(`Remove ${hod.name} as HOD?`)) return;
    try {
      await this.auth.deleteHod(hod.id);
      this.hods = this.hods.filter((item) => item.id !== hod.id);
      if (this.editingId === hod.id) this.clear();
    } catch (error) {
      this.showError(error);
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  clear(): void {
    this.name = '';
    this.email = '';
    this.department = '';
    this.editingId = null;
    this.error = '';
  }

  back(): void {
    this.onBack.emit();
  }

  exit(): void {
    this.onExit.emit();
  }

  private showError(error: unknown): void {
    this.error = error instanceof Error ? error.message : 'HOD request failed.';
    this.changeDetector.markForCheck();
  }
}
