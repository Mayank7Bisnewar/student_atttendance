import { CommonModule } from '@angular/common';
import { Component, OnInit, inject, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Teacher, TeacherCreate } from '../app/core/models';
import { TeacherService } from '../app/core/services/teacher.service';

@Component({
  selector: 'add_teacher',
  standalone: true,
  templateUrl: './add_teacher_component.html',
  styleUrl: './add_teacher_component.scss',
  imports: [CommonModule, FormsModule]
})
export class AddTeacher implements OnInit {
  private teacherService = inject(TeacherService);

  onTeaBack = output<void>();
  onTeaExit = output<void>();

  // Form Fields
  tName = '';
  tMobNum = '';
  tEmail = '';
  tPass = '';
  tDepartment = 'Computer Science & Engineering';
  tSubjects = 'Computer Vision, Operating Systems';

  // State Management
  teachers: Teacher[] = [];
  loading = false;
  submitting = false;
  errorMessage = '';
  successMessage = '';

  ngOnInit(): void {
    this.fetchTeachers();
  }

  fetchTeachers(): void {
    this.loading = true;
    this.errorMessage = '';
    this.teacherService.getAll().subscribe({
      next: (data) => {
        this.teachers = data;
        this.loading = false;
      },
      error: (err) => {
        this.errorMessage = 'Failed to load faculty from backend: ' + err.message;
        this.loading = false;
      }
    });
  }

  save(): void {
    this.errorMessage = '';
    this.successMessage = '';

    if (!this.tName.trim() || !this.tEmail.trim()) {
      this.errorMessage = 'Teacher Name and Email are required.';
      return;
    }

    const subjectsList = this.tSubjects
      .split(',')
      .map((s) => s.trim())
      .filter((s) => s.length > 0);

    const payload: TeacherCreate = {
      name: this.tName.trim(),
      email: this.tEmail.trim(),
      password: this.tPass.trim() || 'teacher123',
      mobile_no: this.tMobNum.trim() || undefined,
      department: this.tDepartment,
      subjects: subjectsList,
      role: 'teacher'
    };

    this.submitting = true;
    this.teacherService.create(payload).subscribe({
      next: (newTeacher) => {
        this.submitting = false;
        this.successMessage = `Faculty "${newTeacher.name}" added successfully!`;
        this.teachers.unshift(newTeacher);
        this.resetForm();
      },
      error: (err) => {
        this.submitting = false;
        this.errorMessage = 'Failed to save faculty: ' + err.message;
      }
    });
  }

  deleteTeacher(teacher: Teacher): void {
    if (!confirm(`Are you sure you want to remove ${teacher.name} (${teacher.email})?`)) {
      return;
    }

    this.teacherService.delete(teacher.id).subscribe({
      next: () => {
        this.teachers = this.teachers.filter((t) => t.id !== teacher.id);
        this.successMessage = `Faculty ${teacher.name} removed.`;
      },
      error: (err) => {
        this.errorMessage = 'Failed to delete faculty member: ' + err.message;
      }
    });
  }

  resetForm(): void {
    this.tName = '';
    this.tMobNum = '';
    this.tEmail = '';
    this.tPass = '';
  }

  back(): void {
    this.onTeaBack.emit();
  }

  exit(): void {
    this.onTeaExit.emit();
  }
}
