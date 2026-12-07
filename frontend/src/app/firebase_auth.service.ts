import { Injectable } from '@angular/core';
import {
  getApp,
  getApps,
  initializeApp,
} from '@firebase/app';
import {
  getAuth,
  GoogleAuthProvider,
  getRedirectResult,
  onAuthStateChanged,
  signInWithPopup,
  signOut,
  type User,
} from '@firebase/auth';
import { environment } from '../environments/environment';

export interface Account {
  id: string;
  email: string;
  name: string;
  role: 'admin' | 'hod' | 'teacher' | 'student';
  department?: string | null;
}

export interface StudentAccount {
  id: string;
  name: string;
  roll_no: string;
  class_name: string;
  department?: string | null;
  father_name?: string | null;
  gender?: string | null;
  age?: string | null;
  year?: string | null;
  semester?: string | null;
  mobile_no?: string | null;
  address?: string | null;
  email?: string | null;
  status?: string;
}

export interface StudentView {
  id: string;
  name: string;
  rollNo: string;
  department?: string | null;
  email: string;
  fatherName: string;
  gender: string;
  age: string;
  year: string;
  sem: string;
  mobileNo: string;
  address: string;
  images: string[];
}

export interface TeacherAccount {
  id: string;
  name: string;
  email: string;
  department?: string | null;
  subjects: string[];
  mobile_no?: string | null;
}

export interface HodAccount {
  id: string;
  name: string;
  email: string;
  department: string;
}

export interface AcademicCalendarItem {
  id: string;
  name: string;
  kind: 'academic_year' | 'quarter' | 'exam' | 'holiday';
  starts_on: string;
  ends_on: string;
  starts_at?: string | null;
  ends_at?: string | null;
  department?: string | null;
  notes?: string | null;
  owner_id: string;
}

export interface StudentAttendanceRecord {
  session_id: string;
  date: string;
  starts_at: string;
  ends_at: string;
  subject: string;
  status: 'present' | 'absent' | 'pending' | 'review';
  confidence: number;
}

export interface FaceEnrollmentFlag {
  id: string;
  student_id: string;
  matched_student_id: string;
  similarity: number;
  flagged_at: string;
  status: string;
}

export type EnrollmentPose = 'left' | 'right' | 'center' | 'down' | 'up';

export interface EnrollmentPhoto {
  pose: EnrollmentPose;
  photo: string;
}

export interface EnrollmentChallenge {
  challenge_id: string;
  poses: EnrollmentPose[];
  expires_at: string;
}

export interface AttendanceSession {
  id: string;
  subject_id: string | null;
  teacher_id: string | null;
  camera_id?: string | null;
  department?: string | null;
  class_name?: string | null;
  semester?: string | null;
  camera_source?: 'fixed' | 'mobile';
  starts_at: string;
  ends_at: string;
  active: boolean;
  ended_at?: string | null;
  timetable_id?: string | null;
  period_number?: number | null;
}

export interface CameraAccount {
  id: string;
  name: string;
  location: string;
  source: string;
  status: string;
  department?: string | null;
  class_name?: string | null;
  semester?: string | null;
}

export interface TeacherCameraAssignment {
  id: string;
  name: string;
  location: string;
  department: string;
  class_name: string;
  semester: string;
  status: string;
}

export interface TeacherCameraAvailability {
  camera_id: string;
  online: boolean;
  message: string;
}

export interface TeacherSessionStart {
  subject_id: string;
  class_name: string;
  semester: string;
  camera_id: string | null;
  camera_source: 'fixed' | 'mobile';
}

export interface AttendanceHealth {
  mode: string;
  automatic_attendance: 'enabled' | 'disabled';
}

export interface TimetablePeriod {
  starts_at: string;
  ends_at: string;
}

export interface WeeklyTimetable {
  id: string;
  name: string;
  starts_on: string;
  ends_on: string | null;
  timezone: string;
  weekdays: number[];
  holidays: string[];
  periods: TimetablePeriod[];
  owner_id: string;
  owner_role: 'admin' | 'teacher';
}

export interface AttendanceResult {
  student_id: string;
  name: string;
  roll_no: string;
  status: 'present' | 'pending' | 'review' | 'absent';
  matched_slots: number;
  confidence: number;
}

export class AuthApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
  }
}

export function formatApiErrorDetail(detail: unknown): string | undefined {
  if (typeof detail === 'string') {
    return detail;
  }
  if (!Array.isArray(detail)) {
    return undefined;
  }

  const messages = detail.flatMap((entry): string[] => {
    if (typeof entry !== 'object' || entry === null || Array.isArray(entry)) {
      return [];
    }

    const validationError = entry as Record<string, unknown>;
    const message = validationError['msg'];
    if (typeof message !== 'string') {
      return [];
    }

    const location = Array.isArray(validationError['loc'])
      ? validationError['loc']
          .filter((part): part is string => typeof part === 'string' && part !== 'body')
          .join('.')
      : '';
    return [location ? `${location}: ${message}` : message];
  });

  return messages.length ? messages.join('; ') : undefined;
}

const firebaseApp = getApps().length
  ? getApp()
  : initializeApp(environment.firebase);
const firebaseAuth = getAuth(firebaseApp);
const googleProvider = new GoogleAuthProvider();

@Injectable({ providedIn: 'root' })
export class FirebaseAuthService {
  async currentUser(): Promise<User | null> {
    await firebaseAuth.authStateReady();
    return firebaseAuth.currentUser;
  }

  watchCurrentUser(callback: (user: User | null) => void): () => void {
    return onAuthStateChanged(firebaseAuth, callback);
  }

  async signInWithGoogle(): Promise<void> {
    await signInWithPopup(firebaseAuth, googleProvider);
  }

  async completeRedirectSignIn(): Promise<void> {
    await getRedirectResult(firebaseAuth);
  }

  async signOut(): Promise<void> {
    await signOut(firebaseAuth);
  }

  session(): Promise<Account> {
    return this.request<Account>('/api/v1/auth/session');
  }

  attendanceHealth(): Promise<AttendanceHealth> {
    return this.request<AttendanceHealth>('/health');
  }

  registerStudent(profile: {
    name: string;
    roll_no: string;
    class_name: string;
  }): Promise<Account> {
    return this.request<Account>('/api/v1/auth/register/student', profile);
  }

  listStudents(): Promise<StudentAccount[]> {
    return this.request<StudentAccount[]>('/api/v1/students');
  }

  createStudent(profile: Omit<StudentAccount, 'id'>): Promise<StudentAccount> {
    return this.request<StudentAccount>('/api/v1/students', profile);
  }

  importStudents(csv: string): Promise<StudentAccount[]> {
    return this.request<StudentAccount[]>('/api/v1/students/import', { csv });
  }

  myEnrollmentStatus(): Promise<{ enrolled: boolean; photo_count: number }> {
    return this.request('/api/v1/students/me/enrollment');
  }

  myProfile(): Promise<StudentAccount> {
    return this.request<StudentAccount>('/api/v1/students/me/profile');
  }

  startMyEnrollmentChallenge(): Promise<EnrollmentChallenge> {
    return this.request('/api/v1/students/me/enrollment/challenge', {});
  }

  validateMyEnrollmentPhoto(
    challengeId: string,
    stepIndex: number,
    photo: string,
  ): Promise<{ valid: boolean; message: string; next_step?: number | null }> {
    return this.request('/api/v1/students/me/enrollment/challenge/step', {
      challenge_id: challengeId,
      step_index: stepIndex,
      photo,
    });
  }

  enrollMyPhotos(
    challengeId: string,
    photos: EnrollmentPhoto[],
  ): Promise<{ enrolled: boolean; photo_count: number }> {
    return this.request('/api/v1/students/me/enroll', {
      challenge_id: challengeId,
      photos,
    });
  }

  updateStudent(
    id: string,
    profile: Omit<StudentAccount, 'id'>,
  ): Promise<StudentAccount> {
    return this.request<StudentAccount>(`/api/v1/students/${id}`, profile, 'PUT');
  }

  deleteStudent(id: string): Promise<void> {
    return this.request(`/api/v1/students/${id}`, undefined, 'DELETE');
  }

  listSessions(): Promise<AttendanceSession[]> {
    return this.request<AttendanceSession[]>('/api/v1/sessions');
  }

  listCameras(): Promise<CameraAccount[]> {
    return this.request<CameraAccount[]>('/api/v1/cameras');
  }

  createCamera(camera: Omit<CameraAccount, 'id'>): Promise<CameraAccount> {
    return this.request<CameraAccount>('/api/v1/cameras', camera);
  }

  deleteCamera(id: string): Promise<void> {
    return this.request(`/api/v1/cameras/${id}`, undefined, 'DELETE');
  }

  listTeacherCameras(
    className: string,
    semester: string,
  ): Promise<TeacherCameraAssignment[]> {
    const query = new URLSearchParams({ class_name: className, semester });
    return this.request<TeacherCameraAssignment[]>(
      `/api/v1/teacher/cameras?${query.toString()}`,
    );
  }

  teacherCameraStatus(
    cameraId: string,
    className: string,
    semester: string,
  ): Promise<TeacherCameraAvailability> {
    const query = new URLSearchParams({ class_name: className, semester });
    return this.request<TeacherCameraAvailability>(
      `/api/v1/teacher/cameras/${cameraId}/status?${query.toString()}`,
    );
  }

  startTeacherSession(
    session: TeacherSessionStart,
  ): Promise<AttendanceSession> {
    return this.request<AttendanceSession>('/api/v1/teacher/sessions', session);
  }

  stopTeacherSession(id: string): Promise<AttendanceSession> {
    return this.request<AttendanceSession>(
      `/api/v1/teacher/sessions/${id}/stop`,
      {},
    );
  }

  submitMobileCameraFrame(
    sessionId: string,
    image: string,
  ): Promise<{ accepted: boolean }> {
    return this.request(`/api/v1/teacher/sessions/${sessionId}/frames`, {
      image,
    });
  }

  createSession(
    session: Omit<AttendanceSession, 'id'>,
  ): Promise<AttendanceSession> {
    return this.request<AttendanceSession>('/api/v1/sessions', session);
  }

  updateSession(
    id: string,
    session: Omit<AttendanceSession, 'id'>,
  ): Promise<AttendanceSession> {
    return this.request<AttendanceSession>(
      `/api/v1/sessions/${id}`,
      session,
      'PUT',
    );
  }

  importTimetable(csv: string): Promise<AttendanceSession[]> {
    return this.request<AttendanceSession[]>('/api/v1/sessions/import', { csv });
  }

  listTimetables(): Promise<WeeklyTimetable[]> {
    return this.request<WeeklyTimetable[]>('/api/v1/timetables');
  }

  createTimetable(
    timetable: Omit<WeeklyTimetable, 'id' | 'owner_id' | 'owner_role'>,
  ): Promise<WeeklyTimetable> {
    return this.request<WeeklyTimetable>('/api/v1/timetables', timetable);
  }

  updateTimetable(
    id: string,
    timetable: Omit<WeeklyTimetable, 'id' | 'owner_id' | 'owner_role'>,
  ): Promise<WeeklyTimetable> {
    return this.request<WeeklyTimetable>(
      `/api/v1/timetables/${id}`,
      timetable,
      'PUT',
    );
  }

  deleteTimetable(id: string): Promise<void> {
    return this.request(`/api/v1/timetables/${id}`, undefined, 'DELETE');
  }

  sessionResults(sessionId: string): Promise<AttendanceResult[]> {
    return this.request<AttendanceResult[]>(
      `/api/v1/sessions/${sessionId}/results`,
    );
  }

  listTeachers(): Promise<TeacherAccount[]> {
    return this.request<TeacherAccount[]>('/api/v1/teachers');
  }

  createTeacher(profile: Omit<TeacherAccount, 'id'>): Promise<TeacherAccount> {
    return this.request<TeacherAccount>('/api/v1/teachers', profile);
  }

  listHods(): Promise<HodAccount[]> {
    return this.request<HodAccount[]>('/api/v1/hods');
  }

  createHod(profile: Omit<HodAccount, 'id'>): Promise<HodAccount> {
    return this.request<HodAccount>('/api/v1/hods', profile);
  }

  updateHod(
    id: string,
    profile: Omit<HodAccount, 'id'>,
  ): Promise<HodAccount> {
    return this.request<HodAccount>(`/api/v1/hods/${id}`, profile, 'PUT');
  }

  deleteHod(id: string): Promise<void> {
    return this.request(`/api/v1/hods/${id}`, undefined, 'DELETE');
  }

  listAcademicCalendar(): Promise<AcademicCalendarItem[]> {
    return this.request<AcademicCalendarItem[]>('/api/v1/academic-calendar');
  }

  myAcademicCalendar(): Promise<AcademicCalendarItem[]> {
    return this.request<AcademicCalendarItem[]>('/api/v1/academic-calendar/me');
  }

  createAcademicCalendarItem(
    item: Omit<AcademicCalendarItem, 'id' | 'owner_id'>,
  ): Promise<AcademicCalendarItem> {
    return this.request<AcademicCalendarItem>('/api/v1/academic-calendar', item);
  }

  updateAcademicCalendarItem(
    id: string,
    item: Omit<AcademicCalendarItem, 'id' | 'owner_id'>,
  ): Promise<AcademicCalendarItem> {
    return this.request<AcademicCalendarItem>(
      `/api/v1/academic-calendar/${id}`,
      item,
      'PUT',
    );
  }

  deleteAcademicCalendarItem(id: string): Promise<void> {
    return this.request(`/api/v1/academic-calendar/${id}`, undefined, 'DELETE');
  }

  myAttendance(
    startsOn?: string,
    endsOn?: string,
  ): Promise<StudentAttendanceRecord[]> {
    const query = new URLSearchParams();
    if (startsOn) query.set('starts_on', startsOn);
    if (endsOn) query.set('ends_on', endsOn);
    const suffix = query.size ? `?${query.toString()}` : '';
    return this.request<StudentAttendanceRecord[]>(
      `/api/v1/students/me/attendance${suffix}`,
    );
  }

  markManualAttendance(sessionId: string, studentId: string): Promise<void> {
    return this.request(
      `/api/v1/sessions/${sessionId}/students/${studentId}/manual-attendance`,
      {},
    );
  }

  listFaceEnrollmentFlags(): Promise<FaceEnrollmentFlag[]> {
    return this.request<FaceEnrollmentFlag[]>('/api/v1/face-enrollment-flags');
  }

  reviewFaceEnrollmentFlag(
    id: string,
    decision: 'approve' | 'reject',
  ): Promise<FaceEnrollmentFlag> {
    return this.request<FaceEnrollmentFlag>(
      `/api/v1/face-enrollment-flags/${id}/review`,
      { decision },
    );
  }

  updateTeacher(
    id: string,
    profile: Omit<TeacherAccount, 'id'>,
  ): Promise<TeacherAccount> {
    return this.request<TeacherAccount>(`/api/v1/teachers/${id}`, profile, 'PUT');
  }

  deleteTeacher(id: string): Promise<void> {
    return this.request(`/api/v1/teachers/${id}`, undefined, 'DELETE');
  }

  private request(
    path: string,
    body: undefined,
    method: 'DELETE',
  ): Promise<void>;
  private request<T>(
    path: string,
    body?: object,
    method?: string,
  ): Promise<T>;
  private async request<T>(
    path: string,
    body?: object,
    method = body ? 'POST' : 'GET',
  ): Promise<unknown> {
    const user = await this.currentUser();
    if (!user) {
      throw new Error('Sign in with Google before continuing.');
    }

    let response: Response;
    try {
      response = await fetch(`${environment.apiBaseUrl}${path}`, {
        method,
        headers: {
          Authorization: `Bearer ${await user.getIdToken()}`,
          ...(body ? { 'Content-Type': 'application/json' } : {}),
        },
        ...(body ? { body: JSON.stringify(body) } : {}),
        signal: AbortSignal.timeout(15_000),
      });
    } catch (error) {
      if (error instanceof DOMException && error.name === 'TimeoutError') {
        throw new Error('Backend request timed out. Check that the API is running.');
      }
      throw error;
    }

    if (!response.ok) {
      const error = (await response.json()) as { detail?: unknown };
      throw new AuthApiError(
        formatApiErrorDetail(error.detail) ??
          `Authentication request failed (${response.status}).`,
        response.status,
      );
    }

    if (response.status === 204) {
      return;
    }
    return (await response.json()) as T;
  }
}
