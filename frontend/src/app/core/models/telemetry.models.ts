export interface DetectionBox {
  track_id: number;
  bbox: [number, number, number, number];
  confidence: number;
  student_id?: string;
  name?: string;
  quality_score?: number;
}

export interface TelemetryHandshake {
  type: 'telemetry_connected';
  timestamp: string;
  status: string;
  fps: number;
}

export interface StreamHeartbeat {
  type: 'stream_heartbeat';
  timestamp: string;
  fps: number;
  active_tracks: number;
  verified_students: string[];
  echo?: any;
}
