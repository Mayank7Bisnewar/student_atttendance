import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, throwError } from 'rxjs';

export const errorInterceptor: HttpInterceptorFn = (req, next) => {
  const router = inject(Router);

  return next(req).pipe(
    catchError((error: HttpErrorResponse) => {
      let errorMessage = 'An unexpected network error occurred.';

      if (error.error instanceof ErrorEvent) {
        // Client-side or network error
        errorMessage = `Network Error: ${error.error.message}`;
      } else {
        // Backend returned an unsuccessful response code
        if (error.status === 401) {
          errorMessage = 'Session expired or invalid credentials. Please log in.';
          // Only redirect if not already on the login page
          if (!router.url.includes('/login')) {
            router.navigate(['/login']);
          }
        } else if (error.status === 403) {
          errorMessage = 'You do not have permission to perform this action.';
        } else if (error.status === 404) {
          errorMessage = error.error?.detail || 'Requested resource was not found.';
        } else if (error.status === 422) {
          const detail = error.error?.detail;
          if (Array.isArray(detail)) {
            errorMessage = detail.map((d: any) => `${d.loc?.join('.') || 'field'}: ${d.msg}`).join(', ');
          } else {
            errorMessage = detail || 'Validation error in request payload.';
          }
        } else if (error.status >= 500) {
          errorMessage = 'Internal Server Error. Please ensure backend services are running.';
        } else if (error.error?.detail) {
          errorMessage = error.error.detail;
        }
      }

      console.error(`[HTTP Error ${error.status}]:`, errorMessage, error);
      return throwError(() => new Error(errorMessage));
    })
  );
};
