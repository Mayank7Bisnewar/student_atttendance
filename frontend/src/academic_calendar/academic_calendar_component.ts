import { Component, OnInit, inject, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  AcademicCalendarItem,
  FirebaseAuthService,
} from '../app/firebase_auth.service';

@Component({
  selector: 'academic_calendar',
  standalone: true,
  imports: [FormsModule],
  templateUrl: 'academic_calendar_component.html',
  styleUrl: 'academic_calendar_component.scss',
})
export class AcademicCalendar implements OnInit {
  private readonly auth = inject(FirebaseAuthService);

  onBack = output<void>();
  onExit = output<void>();
  accountDepartment = '';
  name = '';
  kind: AcademicCalendarItem['kind'] = 'quarter';
  startsOn = '';
  endsOn = '';
  startsAt = '09:00';
  endsAt = '12:00';
  department = '';
  notes = '';
  editingId: string | null = null;
  items: AcademicCalendarItem[] = [];
  error = '';

  async ngOnInit(): Promise<void> {
    try {
      const [account, items] = await Promise.all([
        this.auth.session(),
        this.auth.listAcademicCalendar(),
      ]);
      this.accountDepartment = account.department ?? '';
      this.department = this.accountDepartment;
      this.items = items;
    } catch (error) {
      this.showError(error);
    }
  }

  async save(): Promise<void> {
    this.error = '';
    const item = {
      name: this.name.trim(),
      kind: this.kind,
      starts_on: this.startsOn,
      ends_on: this.endsOn,
      starts_at: this.kind === 'exam' ? this.startsAt : null,
      ends_at: this.kind === 'exam' ? this.endsAt : null,
      department: this.department.trim() || null,
      notes: this.notes.trim() || null,
    };
    try {
      const saved = this.editingId
        ? await this.auth.updateAcademicCalendarItem(this.editingId, item)
        : await this.auth.createAcademicCalendarItem(item);
      this.items = [saved, ...this.items.filter((current) => current.id !== saved.id)];
      this.clear();
    } catch (error) {
      this.showError(error);
    }
  }

  edit(item: AcademicCalendarItem): void {
    this.editingId = item.id;
    this.name = item.name;
    this.kind = item.kind;
    this.startsOn = item.starts_on;
    this.endsOn = item.ends_on;
    this.startsAt = item.starts_at?.slice(0, 5) ?? '09:00';
    this.endsAt = item.ends_at?.slice(0, 5) ?? '12:00';
    this.department = item.department ?? '';
    this.notes = item.notes ?? '';
  }

  async delete(item: AcademicCalendarItem): Promise<void> {
    if (!confirm(`Delete ${item.name} from the academic calendar?`)) return;
    try {
      await this.auth.deleteAcademicCalendarItem(item.id);
      this.items = this.items.filter((current) => current.id !== item.id);
      if (this.editingId === item.id) this.clear();
    } catch (error) {
      this.showError(error);
    }
  }

  clear(): void {
    this.name = '';
    this.kind = 'quarter';
    this.startsOn = '';
    this.endsOn = '';
    this.startsAt = '09:00';
    this.endsAt = '12:00';
    this.department = this.accountDepartment;
    this.notes = '';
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
    this.error = error instanceof Error ? error.message : 'Calendar request failed.';
  }
}
