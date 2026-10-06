export interface AntiProxyRequest {
  session_id: string;
  student_id: string;
  room_id: string;
  confidence: number;
  timestamp?: number;
  landmark_sequence?: [number, number][][];
}

export interface AntiProxyAlert {
  id: string;
  session_id: string;
  student_id: string;
  anomaly_type: string;
  confidence_score: number;
  details: string;
  room_a?: string;
  room_b?: string;
}

export interface AntiProxyVerdict {
  passed: boolean;
  status: string;
  confidence: number;
  details: string;
  alert?: AntiProxyAlert | null;
}

export interface ERPSyncRequest {
  session_id: string;
  roster: Array<{
    student_id: string;
    status: string;
    confidence?: number;
  }>;
  erp_endpoint?: string;
  simulate?: boolean;
}

export interface ERPDispatchRecord {
  id: string;
  session_id: string;
  total_records: number;
  present_count: number;
  absent_count: number;
  status: 'synced' | 'pending' | 'failed' | string;
  erp_endpoint: string;
  response_code: number;
  dispatched_at: string;
}

export interface DefaulterCheckRequest {
  student_id: string;
  student_name: string;
  attended_lectures: number;
  total_lectures: number;
  contact: string;
}

export interface DefaulterAlertResponse {
  status: 'compliant' | 'alert_dispatched' | string;
  severity?: 'critical' | 'warning' | string;
  current_percentage?: number;
  message: string;
}

export interface CopilotQueryRequest {
  prompt: string;
  session_roster: Array<{
    student_id: string;
    name: string;
    roll_no?: string;
    status: string;
  }>;
  session_name?: string;
}

export interface CopilotResponse {
  intent: string;
  reply: string;
  data?: Record<string, any> | null;
  confidence: number;
}

export interface DisputeAuditPackage {
  session_id: string;
  student_id: string;
  student_name: string;
  roll_no: string;
  status: 'verified_present' | 'verified_absent' | 'proxy_flagged' | string;
  presence_percentage: number;
  total_detections: number;
  audit_hash: string;
  evidence_crops: string[];
  verdict_summary: string;
  timestamp: string;
}
