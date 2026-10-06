export interface TeacherCreate {
  name: string;
  email: string;
  password?: string;
  password_hash?: string;
  mobile_no?: string;
  department?: string;
  role?: string;
  subjects?: string[];
}

export interface Teacher extends TeacherCreate {
  id: string;
  created_at: string;
  updated_at: string;
}
