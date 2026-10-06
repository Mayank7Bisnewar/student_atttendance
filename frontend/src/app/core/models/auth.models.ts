export type UserRole = 'admin' | 'teacher' | 'student';

export interface LoginRequest {
  email: string;
  password: string;
}

export interface UserProfile {
  id: string;
  name: string;
  email: string;
  role: UserRole;
  department?: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: UserProfile;
}

export interface BackendHealthResponse {
  status: string;
  mode: string;
}
