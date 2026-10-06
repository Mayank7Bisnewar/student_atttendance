import { HttpClient } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { environment } from '../../../environments/environment';
import {
  AntiProxyRequest,
  AntiProxyVerdict,
  CopilotQueryRequest,
  CopilotResponse,
  DefaulterAlertResponse,
  DefaulterCheckRequest,
  DisputeAuditPackage,
  ERPDispatchRecord,
  ERPSyncRequest
} from '../models';

@Injectable({
  providedIn: 'root'
})
export class AgentService {
  private http = inject(HttpClient);
  private endpoint = `${environment.apiUrl}/agents`;

  /**
   * Agent 3: Evaluates potential cross-room collision and photo spoofing fraud.
   */
  verifyAntiProxy(payload: AntiProxyRequest): Observable<AntiProxyVerdict> {
    return this.http.post<AntiProxyVerdict>(`${this.endpoint}/anti-proxy/verify`, payload);
  }

  /**
   * Agent 4: Automatically packages and syncs session attendance to the College ERP.
   */
  syncToERP(payload: ERPSyncRequest): Observable<ERPDispatchRecord> {
    return this.http.post<ERPDispatchRecord>(`${this.endpoint}/erp/sync`, payload);
  }

  /**
   * Agent 4: Evaluates student threshold (< 75%) and triggers automated parent alerts.
   */
  checkDefaulterAlert(payload: DefaulterCheckRequest): Observable<DefaulterAlertResponse> {
    return this.http.post<DefaulterAlertResponse>(`${this.endpoint}/alerts/defaulters`, payload);
  }

  /**
   * Agent 5: Faculty Conversational Copilot for natural language attendance queries.
   */
  queryCopilot(payload: CopilotQueryRequest): Observable<CopilotResponse> {
    return this.http.post<CopilotResponse>(`${this.endpoint}/copilot/query`, payload);
  }

  /**
   * Agent 5: Cryptographic Audit Dossier to resolve dispute in under 5 seconds.
   */
  getDisputeAudit(
    sessionId: string,
    studentId: string,
    studentName = 'Student',
    rollNo = 'N/A'
  ): Observable<DisputeAuditPackage> {
    return this.http.get<DisputeAuditPackage>(
      `${this.endpoint}/disputes/${sessionId}/${studentId}/audit?student_name=${encodeURIComponent(
        studentName
      )}&roll_no=${encodeURIComponent(rollNo)}`
    );
  }
}
