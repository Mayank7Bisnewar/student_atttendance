import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { environment } from '../../../environments/environment';
import { Teacher, TeacherCreate } from '../models';

@Injectable({
  providedIn: 'root'
})
export class TeacherService {
  private http = inject(HttpClient);
  private endpoint = `${environment.apiUrl}/teachers`;

  getAll(): Observable<Teacher[]> {
    return this.http.get<Teacher[]>(this.endpoint);
  }

  getById(id: string): Observable<Teacher> {
    return this.http.get<Teacher>(`${this.endpoint}/${id}`);
  }

  create(teacher: TeacherCreate): Observable<Teacher> {
    return this.http.post<Teacher>(this.endpoint, teacher);
  }

  update(id: string, updates: Partial<TeacherCreate>): Observable<Teacher> {
    return this.http.put<Teacher>(`${this.endpoint}/${id}`, updates);
  }

  delete(id: string): Observable<void> {
    return this.http.delete<void>(`${this.endpoint}/${id}`);
  }
}
