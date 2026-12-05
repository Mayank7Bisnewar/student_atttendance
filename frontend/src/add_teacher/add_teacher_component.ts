import {
  ChangeDetectorRef,
  Component,
  OnInit,
  inject,
  output,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  Account,
  FirebaseAuthService,
  TeacherAccount,
} from '../app/firebase_auth.service';

@Component({
  selector: 'add_teacher',
  imports: [FormsModule],
  standalone: true,
  styleUrl: 'add_teacher_component.scss',
  templateUrl: 'add_teacher_component.html',
})
export class AddTeacher implements OnInit {
  private readonly auth = inject(FirebaseAuthService);
  private readonly changeDetector = inject(ChangeDetectorRef);

  onTeaBack = output<void>();
  onTeaExit = output<void>();

  tName = '';
  tEmail = '';
  tMobNum = '';
  department = '';
  account: Account | null = null;
  selectedId: string | null = null;
  teachers: TeacherAccount[] = [];
  error = '';
  teacherQuery = '';

  get filteredTeachers(): TeacherAccount[] {
    const query = this.teacherQuery.trim().toLocaleLowerCase();
    if (!query) return this.teachers;
    return this.teachers.filter((teacher) =>
      [teacher.name, teacher.email, teacher.department]
        .some((value) => value?.toLocaleLowerCase().includes(query)),
    );
  }

  async ngOnInit(): Promise<void> {
    await this.loadTeachers();
  }

  async save(): Promise<void> {
    try {
      const teacher = await this.auth.createTeacher(this.profile());
      this.teachers.push(teacher);
      this.clearForm();
    } catch (error) {
      this.showError(error);
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  async update(): Promise<void> {
    if (!this.selectedId) {
      this.error = 'Select a teacher to update.';
      return;
    }

    try {
      const teacher = await this.auth.updateTeacher(this.selectedId, this.profile());
      this.teachers = this.teachers.map((item) =>
        item.id === teacher.id ? teacher : item,
      );
      this.clearForm();
    } catch (error) {
      this.showError(error);
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  clearForm(): void {
    this.tName = '';
    this.tEmail = '';
    this.tMobNum = '';
    this.department = this.account?.department ?? '';
    this.selectedId = null;
    this.error = '';
  }

  edit(teacher: TeacherAccount): void {
    this.selectedId = teacher.id;
    this.tName = teacher.name;
    this.tEmail = teacher.email;
    this.tMobNum = teacher.mobile_no ?? '';
    this.department = teacher.department ?? '';
  }

  async delete(teacher: TeacherAccount): Promise<void> {
    if (!confirm('Do you want to delete this teacher?')) {
      return;
    }

    try {
      await this.auth.deleteTeacher(teacher.id);
      this.teachers = this.teachers.filter((item) => item.id !== teacher.id);
      if (this.selectedId === teacher.id) {
        this.clearForm();
      }
    } catch (error) {
      this.showError(error);
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  back(): void {
    this.onTeaBack.emit();
  }

  exit(): void {
    this.onTeaExit.emit();
  }

  private async loadTeachers(): Promise<void> {
    try {
      [this.account, this.teachers] = await Promise.all([
        this.auth.session(),
        this.auth.listTeachers(),
      ]);
      this.department = this.account.department ?? '';
    } catch (error) {
      this.showError(error);
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  private showError(error: unknown): void {
    this.error = error instanceof Error ? error.message : 'Teacher request failed.';
    this.changeDetector.markForCheck();
  }

  private profile(): Omit<TeacherAccount, 'id'> {
    return {
      name: this.tName.trim(),
      email: this.tEmail.trim(),
      department: this.department.trim(),
      subjects: this.teachers.find((teacher) => teacher.id === this.selectedId)?.subjects ?? [],
      mobile_no: this.tMobNum.trim(),
    };
  }
}
