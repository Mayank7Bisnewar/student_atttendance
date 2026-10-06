import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { environment } from '../../../environments/environment';
import { AttendanceCreate, AttendanceRecord, Camera, CameraCreate, ClassroomSession, Course, CourseCreate, SessionCreate, SystemLog } from '../models';

@Injectable({
  providedIn: 'root'
})
export class AttendanceService {
  private http = inject(HttpClient);
  private apiUrl = environment.apiUrl;

  // Attendance Records
  getAttendance(): Observable<AttendanceRecord[]> {
    return this.http.get<AttendanceRecord[]>(`${this.apiUrl}/attendance`);
  }

  recordAttendance(payload: AttendanceCreate): Observable<AttendanceRecord> {
    return this.http.post<AttendanceRecord>(`${this.apiUrl}/attendance`, payload);
  }

  // Sessions
  getSessions(): Observable<ClassroomSession[]> {
    return this.http.get<ClassroomSession[]>(`${this.apiUrl}/sessions`);
  }

  startSession(payload: SessionCreate): Observable<ClassroomSession> {
    return this.http.post<ClassroomSession>(`${this.apiUrl}/sessions`, payload);
  }

  endSession(sessionId: string): Observable<ClassroomSession> {
    return this.http.put<ClassroomSession>(`${this.apiUrl}/sessions/${sessionId}`, { active: false, ended_at: new Date().toISOString() });
  }

  // Courses / Classes
  getCourses(): Observable<Course[]> {
    return this.http.get<Course[]>(`${this.apiUrl}/classes`);
  }

  createCourse(payload: CourseCreate): Observable<Course> {
    return this.http.post<Course>(`${this.apiUrl}/classes`, payload);
  }

  // Cameras
  getCameras(): Observable<Camera[]> {
    return this.http.get<Camera[]>(`${this.apiUrl}/cameras`);
  }

  registerCamera(payload: CameraCreate): Observable<Camera> {
    return this.http.post<Camera>(`${this.apiUrl}/cameras`, payload);
  }

  // System Logs
  getLogs(): Observable<SystemLog[]> {
    return this.http.get<SystemLog[]>(`${this.apiUrl}/logs`);
  }
}
