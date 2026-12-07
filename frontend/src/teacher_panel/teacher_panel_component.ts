import { CommonModule } from '@angular/common';
import {
  ChangeDetectorRef,
  Component,
  ElementRef,
  OnDestroy,
  OnInit,
  ViewChild,
  inject,
  output,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  Account,
  AttendanceResult,
  AttendanceSession,
  AuthApiError,
  FirebaseAuthService,
  StudentAccount,
  TeacherCameraAssignment,
  TeacherCameraAvailability,
} from '../app/firebase_auth.service';

const MAX_ATTENDANCE_FRAME_PIXELS = 8_000_000;
const MAX_ATTENDANCE_FRAME_BYTES = 2_000_000;
const FRAME_JPEG_QUALITIES = [0.82, 0.72, 0.62, 0.52];

export function fitCameraResolution(
  maxWidth: number,
  maxHeight: number,
): { width: number; height: number } {
  if (
    !Number.isFinite(maxWidth) ||
    !Number.isFinite(maxHeight) ||
    maxWidth <= 0 ||
    maxHeight <= 0
  ) {
    throw new RangeError('Camera capabilities must report positive pixel dimensions.');
  }
  const scale = Math.min(
    1,
    Math.sqrt(MAX_ATTENDANCE_FRAME_PIXELS / (maxWidth * maxHeight)),
  );
  return {
    width: Math.floor(maxWidth * scale),
    height: Math.floor(maxHeight * scale),
  };
}

@Component({
  selector: 'teacher_panel',
  standalone: true,
  templateUrl: 'teacher_panel_component.html',
  styleUrl: 'teacher_panel_component.scss',
  imports: [CommonModule, FormsModule],
})
export class TeacherPanel implements OnInit, OnDestroy {
  private readonly auth = inject(FirebaseAuthService);
  private readonly changeDetector = inject(ChangeDetectorRef);
  private refreshHandle: ReturnType<typeof setInterval> | null = null;
  private mobileFrameHandle: ReturnType<typeof setInterval> | null = null;
  private elapsedHandle: ReturnType<typeof setInterval> | null = null;
  private startupTimeoutHandle: ReturnType<typeof setTimeout> | null = null;
  private uploadingMobileFrame = false;
  mobileStream: MediaStream | null = null;
  mobileCameraResolution = '';

  @ViewChild('mobilePreview') private mobileVideo?: ElementRef<HTMLVideoElement>;

  onExit = output<void>();
  account: Account | null = null;
  students: StudentAccount[] = [];
  sessions: AttendanceSession[] = [];
  cameras: TeacherCameraAssignment[] = [];
  results: AttendanceResult[] = [];
  activeSession: AttendanceSession | null = null;
  cameraAvailability: TeacherCameraAvailability | null = null;
  selectedClass = '';
  selectedSemester = '';
  selectedCameraId = '';
  cameraSource: 'fixed' | 'mobile' = 'fixed';
  subject = 'Class attendance';
  automaticAttendanceEnabled = false;
  elapsedSeconds = 0;
  search = '';
  error = '';
  notice = '';
  loading = true;

  async ngOnInit(): Promise<void> {
    this.startupTimeoutHandle = setTimeout(() => {
      if (this.loading) {
        this.loading = false;
        this.error =
          'Teaching workspace is taking too long to load. Check the API connection and reload.';
        this.changeDetector.markForCheck();
      }
    }, 10_000);
    try {
      const [account, students, sessions, attendanceHealth] = await Promise.all([
        this.auth.session(),
        this.auth.listStudents(),
        this.auth.listSessions(),
        this.auth.attendanceHealth(),
      ]);
      this.account = account;
      this.students = students;
      this.sessions = sessions;
      this.automaticAttendanceEnabled =
        attendanceHealth.automatic_attendance === 'enabled';
      this.selectedClass = this.classOptions[0] ?? '';
      this.selectedSemester = this.semesterOptions[0] ?? '';
      this.activeSession =
        this.sessions.find(
          (session) => session.active && session.class_name && session.semester,
        ) ?? null;
      if (this.activeSession) {
        this.selectedClass = this.activeSession.class_name ?? this.selectedClass;
        this.selectedSemester =
          this.activeSession.semester ?? this.selectedSemester;
        this.cameraSource = this.activeSession.camera_source ?? 'fixed';
        if (this.activeSession.active) this.startElapsedTimer();
      }
      this.loading = false;
      this.changeDetector.markForCheck();
      void this.loadCameras();
      if (this.activeSession) {
        this.startPolling();
        void this.refreshResults();
      }
    } catch (error) {
      this.showError(error, 'Could not load your teaching workspace.');
    } finally {
      if (this.startupTimeoutHandle !== null) {
        clearTimeout(this.startupTimeoutHandle);
        this.startupTimeoutHandle = null;
      }
      this.loading = false;
    }
  }

  ngOnDestroy(): void {
    if (this.startupTimeoutHandle !== null) {
      clearTimeout(this.startupTimeoutHandle);
      this.startupTimeoutHandle = null;
    }
    this.stopPolling();
    this.stopElapsedTimer();
    this.stopMobileFrameUpload();
    this.stopMobilePreview();
  }

  get classOptions(): string[] {
    return [
      ...new Set(
        this.students
          .filter((student) => (student.status ?? 'active') === 'active')
          .map((student) => student.class_name),
      ),
    ]
      .filter(Boolean)
      .sort();
  }

  get semesterOptions(): string[] {
    return [
      ...new Set(
        this.students
          .filter(
            (student) =>
              student.class_name === this.selectedClass &&
              (student.status ?? 'active') === 'active',
          )
          .map((student) => student.semester ?? '')
          .filter(Boolean),
      ),
    ].sort((left, right) => left.localeCompare(right, undefined, { numeric: true }));
  }

  get filteredResults(): AttendanceResult[] {
    const notPresent = this.results.filter((result) => result.status !== 'present');
    const query = this.search.trim().toLocaleLowerCase();
    if (!query) return notPresent;
    return notPresent.filter(
      (result) =>
        result.name.toLocaleLowerCase().includes(query) ||
        result.roll_no.toLocaleLowerCase().includes(query),
    );
  }

  get presentCount(): number {
    return this.results.filter((result) => result.status === 'present').length;
  }

  get needsReviewCount(): number {
    return this.results.filter((result) => result.status !== 'present').length;
  }

  get elapsedTime(): string {
    const hours = Math.floor(this.elapsedSeconds / 3600);
    const minutes = Math.floor((this.elapsedSeconds % 3600) / 60);
    const seconds = this.elapsedSeconds % 60;
    return [hours, minutes, seconds]
      .map((value) => String(value).padStart(2, '0'))
      .join(':');
  }

  get sessionSetupGuidance(): string {
    if (!this.account?.department) {
      return 'Ask an administrator to assign your department before starting attendance.';
    }
    if (!this.classOptions.length) {
      return 'No active students are available. Add students to the roster first.';
    }
    if (!this.selectedClass) {
      return 'Choose a class with active students.';
    }
    if (!this.selectedSemester) {
      return 'Set a semester for the active students in this class.';
    }
    if (this.cameraSource === 'fixed' && !this.selectedCameraId) {
      return 'No classroom camera is assigned. Select this device’s camera or ask an administrator to assign one.';
    }
    return '';
  }

  async classChanged(): Promise<void> {
    this.selectedSemester = this.semesterOptions[0] ?? '';
    await this.loadCameras();
  }

  async semesterChanged(): Promise<void> {
    await this.loadCameras();
  }

  async cameraChanged(): Promise<void> {
    this.cameraAvailability = null;
    if (this.cameraSource === 'fixed') {
      this.stopMobilePreview();
      await this.checkCamera();
    } else {
      await this.startMobilePreview();
    }
  }

  async enableMobileCamera(): Promise<void> {
    if (await this.startMobilePreview() && this.activeSession?.active) {
      this.startMobileFrameUpload();
    }
  }

  async checkCamera(): Promise<void> {
    const camera = this.cameras.find((item) => item.id === this.selectedCameraId);
    if (!camera || !this.selectedClass || !this.selectedSemester) {
      this.cameraAvailability = null;
      return;
    }
    try {
      this.cameraAvailability = await this.auth.teacherCameraStatus(
        camera.id,
        this.selectedClass,
        this.selectedSemester,
      );
    } catch (error) {
      this.showError(error, 'Could not check the classroom camera.');
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  async startSession(): Promise<void> {
    this.error = '';
    this.notice = '';
    if (
      !this.selectedClass ||
      !this.selectedSemester ||
      (this.cameraSource === 'fixed' && !this.selectedCameraId) ||
      !this.subject.trim()
    ) {
      this.error =
        this.sessionSetupGuidance ||
        'Choose a class and semester and enter a subject first.';
      return;
    }
    if (this.cameraSource === 'mobile' && !(await this.startMobilePreview())) {
      return;
    }
    if (this.cameraSource === 'fixed') {
      await this.checkCamera();
      if (!this.cameraAvailability?.online) {
        this.cameraSource = 'mobile';
        const previewStarted = await this.startMobilePreview();
        if (previewStarted) {
          this.error =
            'The classroom camera is offline. The mobile preview is ready; start attendance again to continue.';
        }
        return;
      }
    }

    try {
      this.activeSession = await this.auth.startTeacherSession({
        subject_id: this.subject.trim(),
        class_name: this.selectedClass,
        semester: this.selectedSemester,
        camera_id: this.selectedCameraId || null,
        camera_source: this.cameraSource,
      });
      this.sessions = [this.activeSession, ...this.sessions];
      this.startElapsedTimer();
      await this.refreshResults();
      this.startPolling();
      if (this.cameraSource === 'mobile') {
        this.startMobileFrameUpload();
      }
      this.notice = 'Attendance session started.';
    } catch (error) {
      if (error instanceof AuthApiError && error.status === 503) {
        this.cameraSource = 'mobile';
        this.cameraAvailability = {
          camera_id: this.selectedCameraId,
          online: false,
          message: 'Classroom camera is unavailable. Use this device instead.',
        };
        await this.startMobilePreview();
      }
      this.showError(error, 'Could not start the attendance session.');
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  async stopSession(): Promise<void> {
    if (!this.activeSession) return;
    this.error = '';
    this.notice = '';
    try {
      this.activeSession = await this.auth.stopTeacherSession(
        this.activeSession.id,
      );
      this.sessions = this.sessions.map((session) =>
        session.id === this.activeSession?.id ? this.activeSession : session,
      );
      await this.refreshResults();
      this.stopPolling();
      this.stopElapsedTimer();
      this.stopMobileFrameUpload();
      this.stopMobilePreview();
      this.notice = 'Attendance session stopped.';
    } catch (error) {
      this.showError(error, 'Could not stop the attendance session.');
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  async markPresent(studentId: string): Promise<void> {
    if (!this.activeSession) return;
    this.error = '';
    this.notice = '';
    try {
      await this.auth.markManualAttendance(this.activeSession.id, studentId);
      await this.refreshResults();
      this.notice = 'Student marked present.';
    } catch (error) {
      this.showError(error, 'Could not record attendance.');
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  exit(): void {
    this.stopPolling();
    this.stopElapsedTimer();
    this.stopMobileFrameUpload();
    this.stopMobilePreview();
    this.onExit.emit();
  }

  private async loadCameras(): Promise<void> {
    this.error = '';
    this.cameras = [];
    this.selectedCameraId = '';
    this.cameraAvailability = null;
    if (!this.selectedClass || !this.selectedSemester) return;
    try {
      this.cameras = await this.auth.listTeacherCameras(
        this.selectedClass,
        this.selectedSemester,
      );
      this.selectedCameraId = this.cameras[0]?.id ?? '';
    } catch (error) {
      this.showError(error, 'Could not load assigned classroom cameras.');
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  private async refreshResults(): Promise<void> {
    if (!this.activeSession) return;
    try {
      const sessionId = this.activeSession.id;
      const [results, sessions] = await Promise.all([
        this.auth.sessionResults(sessionId),
        this.auth.listSessions(),
      ]);
      this.results = results;
      this.sessions = sessions;
      const updatedSession = sessions.find((session) => session.id === sessionId);
      if (updatedSession) {
        this.activeSession = updatedSession;
        if (!updatedSession.active) {
          this.stopPolling();
          this.stopElapsedTimer();
          this.stopMobileFrameUpload();
          this.stopMobilePreview();
        }
      }
    } catch (error) {
      this.showError(error, 'Could not refresh the class roster.');
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  private startPolling(): void {
    this.stopPolling();
    this.refreshHandle = setInterval(() => {
      void this.refreshResults();
    }, 5000);
  }

  private startElapsedTimer(): void {
    this.stopElapsedTimer();
    this.updateElapsedTime();
    this.elapsedHandle = setInterval(() => this.updateElapsedTime(), 1000);
  }

  private updateElapsedTime(): void {
    if (!this.activeSession?.active) return;
    this.elapsedSeconds = Math.max(
      0,
      Math.floor((Date.now() - Date.parse(this.activeSession.starts_at)) / 1000),
    );
    this.changeDetector.markForCheck();
  }

  private stopElapsedTimer(): void {
    if (this.elapsedHandle !== null) {
      clearInterval(this.elapsedHandle);
      this.elapsedHandle = null;
    }
  }

  private stopPolling(): void {
    if (this.refreshHandle !== null) {
      clearInterval(this.refreshHandle);
      this.refreshHandle = null;
    }
  }

  private async startMobilePreview(): Promise<boolean> {
    if (this.mobileStream) {
      const attached = await this.attachMobilePreview();
      if (!attached) this.stopMobilePreview();
      return attached;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      this.error = 'This browser does not support camera access.';
      this.changeDetector.markForCheck();
      return false;
    }
    try {
      this.error = '';
      this.notice = '';
      this.mobileStream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: { ideal: 'environment' },
          width: { ideal: 1920 },
          height: { ideal: 1080 },
        },
        audio: false,
      });
      await this.requestBestCameraResolution(this.mobileStream);
      this.changeDetector.markForCheck();
      if (!(await this.attachMobilePreview())) {
        this.stopMobilePreview();
        return false;
      }
      this.error = '';
      this.changeDetector.markForCheck();
      return true;
    } catch (error) {
      this.stopMobilePreview();
      this.showError(error, 'Camera access was denied or unavailable.');
      return false;
    }
  }

  private async requestBestCameraResolution(stream: MediaStream): Promise<void> {
    const track = stream.getVideoTracks()[0];
    if (!track) return;

    try {
      const { width, height } = track.getCapabilities();
      const maxWidth = width?.max ?? 1920;
      const maxHeight = height?.max ?? 1080;
      const target = fitCameraResolution(maxWidth, maxHeight);
      await track.applyConstraints({
        width: { ideal: target.width },
        height: { ideal: target.height },
      });
    } catch (error) {
      this.notice = error instanceof Error
        ? `Using the camera's default resolution: ${error.message}`
        : 'Using the camera’s default resolution; the higher mode was unavailable.';
    }

    const settings = track.getSettings();
    this.mobileCameraResolution = settings.width && settings.height
      ? `${settings.width} × ${settings.height}`
      : '';
  }

  private async attachMobilePreview(): Promise<boolean> {
    if (!this.mobileStream || !this.mobileVideo?.nativeElement) return true;
    this.mobileVideo.nativeElement.srcObject = this.mobileStream;
    try {
      await this.mobileVideo.nativeElement.play();
      return true;
    } catch (error) {
      this.showError(error, 'Could not start the mobile camera preview.');
      return false;
    }
  }
  private stopMobilePreview(): void {
    this.stopMobileFrameUpload();
    this.mobileStream?.getTracks().forEach((track) => track.stop());
    this.mobileStream = null;
    this.mobileCameraResolution = '';
    if (this.mobileVideo?.nativeElement) {
      this.mobileVideo.nativeElement.srcObject = null;
    }
  }

  private startMobileFrameUpload(): void {
    this.stopMobileFrameUpload();
    void this.uploadMobileFrame();
    this.mobileFrameHandle = setInterval(() => {
      void this.uploadMobileFrame();
    }, 5000);
  }

  private async uploadMobileFrame(): Promise<void> {
    const session = this.activeSession;
    const video = this.mobileVideo?.nativeElement;
    if (
      this.uploadingMobileFrame ||
      !session?.active ||
      !this.mobileStream ||
      !video?.videoWidth ||
      !video.videoHeight
    ) {
      return;
    }
    this.uploadingMobileFrame = true;
    const canvas = document.createElement('canvas');
    const scale = Math.min(
      1,
      Math.sqrt(
        MAX_ATTENDANCE_FRAME_PIXELS / (video.videoWidth * video.videoHeight),
      ),
    );
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    try {
      const context = canvas.getContext('2d');
      if (!context) throw new Error('Could not capture a camera frame.');
      context.drawImage(video, 0, 0, canvas.width, canvas.height);
      await this.auth.submitMobileCameraFrame(
        session.id,
        await this.encodeAttendanceFrame(canvas),
      );
    } catch (error) {
      this.stopMobileFrameUpload();
      this.showError(error, 'Could not send camera frames for attendance.');
    } finally {
      this.uploadingMobileFrame = false;
    }
  }

  private async encodeAttendanceFrame(canvas: HTMLCanvasElement): Promise<string> {
    for (const quality of FRAME_JPEG_QUALITIES) {
      const blob = await new Promise<Blob>((resolve, reject) => {
        canvas.toBlob(
          (encoded) => encoded
            ? resolve(encoded)
            : reject(new Error('Could not encode the camera frame.')),
          'image/jpeg',
          quality,
        );
      });
      if (blob.size <= MAX_ATTENDANCE_FRAME_BYTES) {
        return new Promise<string>((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => typeof reader.result === 'string'
            ? resolve(reader.result)
            : reject(new Error('Could not read the encoded camera frame.'));
          reader.onerror = () => reject(new Error('Could not read the encoded camera frame.'));
          reader.readAsDataURL(blob);
        });
      }
    }
    throw new Error('Camera frame exceeds the 2MB upload limit after compression.');
  }

  private stopMobileFrameUpload(): void {
    if (this.mobileFrameHandle !== null) {
      clearInterval(this.mobileFrameHandle);
      this.mobileFrameHandle = null;
    }
  }

  private showError(error: unknown, fallback: string): void {
    this.error = error instanceof Error ? error.message : fallback;
    this.changeDetector.markForCheck();
  }
}
