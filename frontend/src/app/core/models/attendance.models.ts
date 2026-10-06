export interface CourseCreate {
  name: string;
  code: string;
  schedule?: Record<string, any>;
}

export interface Course extends CourseCreate {
  id: string;
  created_at: string;
  updated_at: string;
}

export interface CameraCreate {
  name: string;
  location: string;
  source?: string;
  status?: string;
}

export interface Camera extends CameraCreate {
  id: string;
  created_at: string;
  updated_at: string;
}

export interface SessionCreate {
  subject_id: string;
  teacher_id: string;
  camera_id?: string;
  active?: boolean;
}

export interface ClassroomSession extends SessionCreate {
  id: string;
  started_at: string;
  ended_at?: string;
  created_at: string;
  updated_at: string;
}

export interface AttendanceCreate {
  session_id: string;
  student_id: string;
  status?: 'present' | 'absent' | 'late' | string;
  confidence: number;
  camera_id?: string;
}

export interface AttendanceRecord extends AttendanceCreate {
  id: string;
  timestamp: string;
  created_at: string;
  updated_at: string;
}

export interface SystemLog {
  id: string;
  level: string;
  event_type: string;
  message: string;
  timestamp: string;
}
