import { Injectable, signal } from '@angular/core';
import { Observable, Subject } from 'rxjs';
import { environment } from '../../../environments/environment';
import { StreamHeartbeat, TelemetryHandshake } from '../models';

export type LiveFeedMessage = TelemetryHandshake | StreamHeartbeat | any;

@Injectable({
  providedIn: 'root'
})
export class WebSocketService {
  private socket: WebSocket | null = null;
  private messageSubject = new Subject<LiveFeedMessage>();
  private isConnectedSignal = signal<boolean>(false);
  private lastFpsSignal = signal<number>(0);
  private activeTracksSignal = signal<number>(0);

  readonly isConnected = this.isConnectedSignal.asReadonly();
  readonly lastFps = this.lastFpsSignal.asReadonly();
  readonly activeTracks = this.activeTracksSignal.asReadonly();

  connectLiveFeed(): Observable<LiveFeedMessage> {
    if (this.socket && (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)) {
      return this.messageSubject.asObservable();
    }

    const wsUrl = `${environment.wsUrl}/ws/live-feed`;
    try {
      this.socket = new WebSocket(wsUrl);

      this.socket.onopen = () => {
        this.isConnectedSignal.set(true);
        console.log('[WebSocket] Connected to Live Feed:', wsUrl);
      };

      this.socket.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data);
          if (data.fps !== undefined) {
            this.lastFpsSignal.set(data.fps);
          }
          if (data.active_tracks !== undefined) {
            this.activeTracksSignal.set(data.active_tracks);
          }
          this.messageSubject.next(data);
        } catch (e) {
          console.warn('[WebSocket] Non-JSON payload received:', event.data);
        }
      };

      this.socket.onerror = (err) => {
        console.warn('[WebSocket] Live Feed error:', err);
        this.isConnectedSignal.set(false);
      };

      this.socket.onclose = () => {
        this.isConnectedSignal.set(false);
        console.log('[WebSocket] Live Feed disconnected.');
        // Reconnect after 3 seconds if needed
        setTimeout(() => {
          if (!this.isConnectedSignal()) {
            this.connectLiveFeed();
          }
        }, 3000);
      };
    } catch (err) {
      console.warn('[WebSocket] Connection failed to initialize:', err);
      this.isConnectedSignal.set(false);
    }

    return this.messageSubject.asObservable();
  }

  sendPing(payload: Record<string, any> = { ping: true }): void {
    if (this.socket && this.socket.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(payload));
    }
  }

  disconnect(): void {
    if (this.socket) {
      this.socket.close();
      this.socket = null;
      this.isConnectedSignal.set(false);
    }
  }
}
