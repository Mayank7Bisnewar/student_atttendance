export interface FaceAsset {
  slot: 'erp' | 'live_frontal' | 'live_left' | 'live_right' | string;
  image_path: string;
  quality_score: number;
  embedding?: number[];
  captured_at?: string;
}

export interface StudentCreate {
  name: string;
  roll_no: string;
  class_name: string;
  department?: string;
  father_name?: string;
  gender?: string;
  age?: number;
  branch?: string;
  year?: number;
  semester?: number;
  mobile_no?: string;
  email?: string;
  address?: string;
  face_embeddings?: number[][];
  assets?: FaceAsset[];
  status?: string;
}

export interface Student extends StudentCreate {
  id: string;
  created_at: string;
  updated_at: string;
}

export interface StudentGalleryResponse {
  student_id: string;
  name: string;
  roll_no: string;
  class_name: string;
  total_assets: number;
  assets: FaceAsset[];
}
