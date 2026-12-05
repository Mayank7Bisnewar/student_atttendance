import { Component, output } from '@angular/core';
import { AddStudent } from '../add_student/add_student_component';
import { AddTeacher } from '../add_teacher/add_teacher_component';
import { AcademicCalendar } from '../academic_calendar/academic_calendar_component';
import { CameraManagement } from '../camera_management/camera_management_component';
import { SetAttendance } from '../set_attendance/set_attendance_component';

@Component({
  selector: 'hod_panel',
  standalone: true,
  imports: [AddStudent, AddTeacher, AcademicCalendar, CameraManagement, SetAttendance],
  templateUrl: 'hod_panel_component.html',
  styleUrl: 'hod_panel_component.scss',
})
export class HodPanel {
  onExit = output<void>();
  view:
    | 'home'
    | 'students'
    | 'teachers'
    | 'attendance'
    | 'calendar'
    | 'cameras' = 'home';
  sidebarCollapsed = false;
  mobileNavOpen = false;

  get viewTitle(): string {
    return {
      home: 'Overview',
      students: 'Students',
      teachers: 'Faculty',
      attendance: 'Attendance',
      calendar: 'Academic calendar',
      cameras: 'Classroom cameras',
    }[this.view];
  }

  exit(): void {
    this.onExit.emit();
  }
}
