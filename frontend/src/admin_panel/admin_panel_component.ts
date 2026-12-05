import { Component, OnInit, inject, output } from '@angular/core';
import { AcademicCalendar } from '../academic_calendar/academic_calendar_component';
import { AddHod } from '../add_hod/add_hod_component';
import { AddStudent } from '../add_student/add_student_component';
import { AddTeacher } from '../add_teacher/add_teacher_component';
import { CameraManagement } from '../camera_management/camera_management_component';
import {
  FaceEnrollmentFlag,
  FirebaseAuthService,
} from '../app/firebase_auth.service';
import { SetAttendance } from '../set_attendance/set_attendance_component';

@Component({
  selector: 'admin_panel',
  standalone: true,
  templateUrl: 'admin_panel_component.html',
  styleUrl: 'admin_panel_component.scss',
  imports: [
    AcademicCalendar,
    AddHod,
    AddStudent,
    AddTeacher,
    CameraManagement,
    SetAttendance,
  ],
})
export class AdminPanel implements OnInit {
  private readonly auth = inject(FirebaseAuthService);

  onExit = output<void>();
  view:
    | 'home'
    | 'attendance'
    | 'students'
    | 'teachers'
    | 'hods'
    | 'calendar'
    | 'cameras' = 'home';
  flags: FaceEnrollmentFlag[] = [];
  error = '';
  sidebarCollapsed = false;
  mobileNavOpen = false;

  get viewTitle(): string {
    return {
      home: 'Overview',
      attendance: 'Attendance',
      students: 'Students',
      teachers: 'Faculty',
      hods: 'Department heads',
      calendar: 'Academic calendar',
      cameras: 'Classroom cameras',
    }[this.view];
  }

  async ngOnInit(): Promise<void> {
    await this.refreshFaceFlags();
  }

  async refreshFaceFlags(): Promise<void> {
    try {
      this.flags = await this.auth.listFaceEnrollmentFlags();
    } catch (error) {
      this.showError(error);
    }
  }

  async reviewFlag(
    flag: FaceEnrollmentFlag,
    decision: 'approve' | 'reject',
  ): Promise<void> {
    try {
      await this.auth.reviewFaceEnrollmentFlag(flag.id, decision);
      this.flags = this.flags.filter((item) => item.id !== flag.id);
    } catch (error) {
      this.showError(error);
    }
  }

  exit(): void {
    this.onExit.emit();
  }

  private showError(error: unknown): void {
    this.error = error instanceof Error ? error.message : 'Administrator request failed.';
  }
}
