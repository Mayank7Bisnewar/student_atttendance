import { CommonModule } from '@angular/common';
import { Component, OnInit, inject, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Student, StudentCreate, StudentGalleryResponse } from '../app/core/models';
import { StudentService } from '../app/core/services/student.service';

@Component({
  selector: 'add_student',
  standalone: true,
  templateUrl: './add_student_component.html',
  styleUrl: './add_student_component.scss',
  imports: [CommonModule, FormsModule]
})
export class AddStudent implements OnInit {
  private studentService = inject(StudentService);

  onStuBack = output<void>();
  onStuExit = output<void>();

  // Form Fields
  rollNo = '';
  name = '';
  fatherName = '';
  gender = 'male';
  age = '';
  branch = 'CSE';
  year = '2026';
  sem = '4';
  mobileNo = '';
  email = '';
  address = '';
  department = 'Computer Science & Engineering';

  // State Management
  students: Student[] = [];
  loading = false;
  submitting = false;
  errorMessage = '';
  successMessage = '';

  // Face Gallery Modal
  selectedGallery: StudentGalleryResponse | null = null;
  loadingGallery = false;

  ngOnInit(): void {
    this.fetchStudents();
  }

  fetchStudents(): void {
    this.loading = true;
    this.errorMessage = '';
    this.studentService.getAll().subscribe({
      next: (data) => {
        this.students = data;
        this.loading = false;
      },
      error: (err) => {
        this.errorMessage = 'Failed to load students from backend: ' + err.message;
        this.loading = false;
      }
    });
  }

  save(): void {
    this.errorMessage = '';
    this.successMessage = '';

    if (!this.name.trim() || !this.rollNo.trim()) {
      this.errorMessage = 'Student Name and Roll Number are required.';
      return;
    }

    const payload: StudentCreate = {
      name: this.name.trim(),
      roll_no: this.rollNo.trim(),
      class_name: `${this.branch}-${this.year}`,
      department: this.department,
      father_name: this.fatherName.trim() || undefined,
      gender: this.gender,
      age: this.age ? parseInt(this.age, 10) : undefined,
      branch: this.branch,
      year: this.year ? parseInt(this.year, 10) : undefined,
      semester: this.sem ? parseInt(this.sem, 10) : undefined,
      mobile_no: this.mobileNo.trim() || undefined,
      email: this.email.trim() || undefined,
      address: this.address.trim() || undefined,
      status: 'active'
    };

    this.submitting = true;
    this.studentService.create(payload).subscribe({
      next: (newStudent) => {
        this.submitting = false;
        this.successMessage = `Student "${newStudent.name}" enrolled successfully!`;
        this.students.unshift(newStudent);
        this.resetForm();
      },
      error: (err) => {
        this.submitting = false;
        this.errorMessage = 'Failed to save student: ' + err.message;
      }
    });
  }

  deleteStudent(student: Student): void {
    if (!confirm(`Are you sure you want to delete ${student.name} (Roll: ${student.roll_no})?`)) {
      return;
    }

    this.studentService.delete(student.id).subscribe({
      next: () => {
        this.students = this.students.filter((s) => s.id !== student.id);
        this.successMessage = `Student ${student.name} removed.`;
      },
      error: (err) => {
        this.errorMessage = 'Failed to delete student: ' + err.message;
      }
    });
  }

  openGallery(student: Student): void {
    this.loadingGallery = true;
    this.studentService.getGallery(student.id).subscribe({
      next: (gallery) => {
        this.selectedGallery = gallery;
        this.loadingGallery = false;
      },
      error: (err) => {
        this.loadingGallery = false;
        alert('Could not retrieve biometric gallery: ' + err.message);
      }
    });
  }

  closeGallery(): void {
    this.selectedGallery = null;
  }

  resetForm(): void {
    this.rollNo = '';
    this.name = '';
    this.fatherName = '';
    this.age = '';
    this.mobileNo = '';
    this.email = '';
    this.address = '';
  }

  exit(): void {
    this.onStuExit.emit();
  }

  back(): void {
    this.onStuBack.emit();
  }
}