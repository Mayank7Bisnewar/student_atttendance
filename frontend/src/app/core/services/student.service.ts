import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { environment } from '../../../environments/environment';
import { FaceAsset, Student, StudentCreate, StudentGalleryResponse } from '../models';

@Injectable({
  providedIn: 'root'
})
export class StudentService {
  private http = inject(HttpClient);
  private endpoint = `${environment.apiUrl}/students`;

  getAll(): Observable<Student[]> {
    return this.http.get<Student[]>(this.endpoint);
  }

  getById(id: string): Observable<Student> {
    return this.http.get<Student>(`${this.endpoint}/${id}`);
  }

  create(student: StudentCreate): Observable<Student> {
    return this.http.post<Student>(this.endpoint, student);
  }

  update(id: string, updates: Partial<StudentCreate>): Observable<Student> {
    return this.http.put<Student>(`${this.endpoint}/${id}`, updates);
  }

  delete(id: string): Observable<void> {
    return this.http.delete<void>(`${this.endpoint}/${id}`);
  }

  getGallery(studentId: string): Observable<StudentGalleryResponse> {
    return this.http.get<StudentGalleryResponse>(`${this.endpoint}/${studentId}/gallery`);
  }

  addAsset(studentId: string, asset: FaceAsset): Observable<{ status: string; student_id: string; slot: string; total_assets: number }> {
    return this.http.post<any>(`${this.endpoint}/${studentId}/assets`, asset);
  }
}
