import {
  ChangeDetectorRef,
  Component,
  ElementRef,
  OnDestroy,
  OnInit,
  ViewChild,
  inject,
  output,
  signal,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import {
  AcademicCalendarItem,
  AuthApiError,
  EnrollmentPhoto,
  EnrollmentPose,
  FirebaseAuthService,
  StudentAccount,
  StudentAttendanceRecord,
} from '../app/firebase_auth.service';
import { assessLighting, type LightingState } from './lighting_quality';

@Component({
  selector: 'student_panel',
  standalone: true,
  templateUrl: 'student_panel_component.html',
  styleUrl: 'student_panel_component.scss',
  imports: [CommonModule, FormsModule],
})
export class StudentPanel implements OnInit, OnDestroy {
  private readonly auth = inject(FirebaseAuthService);
  private readonly changeDetector = inject(ChangeDetectorRef);

  @ViewChild('camera')
  private camera?: ElementRef<HTMLVideoElement>;

  onExit = output<void>();
  readonly photoDirections: Record<EnrollmentPose, string> = {
    left: 'Turn your face slightly to your left.',
    right: 'Turn your face slightly to your right.',
    center: 'Face the camera directly and keep your head level.',
    down: 'Lower your chin slightly.',
    up: 'Raise your chin slightly.',
  };
  challengeId = '';
  challengePoses: EnrollmentPose[] = [];
  currentStep = 0;
  capturedPhotos: Partial<Record<EnrollmentPose, string>> = {};
  pendingPhoto = '';
  cameraActive = false;
  photoChecking = false;
  lightingState = signal<LightingState>('checking');
  enrolled = false;
  profile: StudentAccount | null = null;
  busy = false;
  error = '';
  calendarItems: AcademicCalendarItem[] = [];
  attendance: StudentAttendanceRecord[] = [];
  selectedPeriodId = '';
  private cameraStream: MediaStream | null = null;
  private lightingHandle: ReturnType<typeof setInterval> | null = null;

  async ngOnInit(): Promise<void> {
    try {
      const [profile, status, calendar] = await Promise.all([
        this.auth.myProfile(),
        this.auth.myEnrollmentStatus(),
        this.auth.myAcademicCalendar(),
      ]);
      this.profile = profile;
      this.enrolled = status.enrolled;
      this.calendarItems = calendar.filter((item) =>
        ['academic_year', 'quarter', 'exam'].includes(item.kind),
      );
      await this.loadAttendance();
    } catch (error) {
      this.showError(error);
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  ngOnDestroy(): void {
    this.stopCamera();
  }

  async startEnrollment(): Promise<void> {
    this.error = '';
    if (!navigator.mediaDevices?.getUserMedia) {
      this.error = 'Live camera capture requires a supported browser on HTTPS or localhost.';
      return;
    }

    this.busy = true;
    try {
      this.resetCapture();
      this.cameraStream = await navigator.mediaDevices.getUserMedia({
        audio: false,
        video: {
          facingMode: { ideal: 'user' },
          width: { ideal: 640 },
          height: { ideal: 480 },
        },
      });
      const video = this.camera?.nativeElement;
      if (!video) throw new Error('Camera preview is unavailable. Reload the page and try again.');
      video.srcObject = this.cameraStream;
      this.cameraActive = true;
      this.changeDetector.markForCheck();
      await video.play();
      await this.waitForFirstFrame(video);
      this.startLightingMonitor(video);

      const challenge = await this.auth.startMyEnrollmentChallenge();
      this.challengeId = challenge.challenge_id;
      this.challengePoses = challenge.poses;
    } catch (error) {
      this.resetCapture();
      this.showError(error);
    } finally {
      this.busy = false;
      this.changeDetector.markForCheck();
    }
  }

  async capturePose(): Promise<void> {
    const pose = this.challengePoses[this.currentStep];
    const video = this.camera?.nativeElement;
    if (
      !this.challengeId ||
      !pose ||
      !video ||
      video.readyState < 2 ||
      !video.videoWidth ||
      !video.videoHeight
    ) {
      this.error = 'The camera is not ready. Restart the capture and try again.';
      return;
    }
    if (this.lightingState() !== 'ready') {
      this.error = this.lightingMessage;
      return;
    }

    this.photoChecking = true;
    this.error = '';
    try {
      this.pendingPhoto = await this.capturePhoto(video);
    } catch (error) {
      this.showError(error);
    } finally {
      this.photoChecking = false;
      this.changeDetector.markForCheck();
    }
  }

  async acceptPhoto(): Promise<void> {
    const pose = this.challengePoses[this.currentStep];
    if (!this.challengeId || !pose || !this.pendingPhoto) {
      this.error = 'Capture a photo before continuing.';
      return;
    }

    this.photoChecking = true;
    this.error = '';
    try {
      const result = await this.auth.validateMyEnrollmentPhoto(
        this.challengeId,
        this.currentStep,
        this.pendingPhoto,
      );
      if (!result.valid) {
        this.error = result.message;
        return;
      }
      if (result.next_step !== this.currentStep + 1) {
        throw new Error(
          'The server could not confirm the capture order. Restart the camera challenge.',
        );
      }
      this.capturedPhotos[pose] = this.pendingPhoto;
      this.pendingPhoto = '';
      this.currentStep += 1;
      if (this.currentStep === this.challengePoses.length) this.stopCamera();
    } catch (error) {
      if (
        error instanceof AuthApiError &&
        [404, 409, 410].includes(error.status)
      ) {
        this.resetCapture();
      }
      this.showError(error);
    } finally {
      this.photoChecking = false;
      this.changeDetector.markForCheck();
    }
  }

  retakePhoto(): void {
    this.pendingPhoto = '';
    this.error = '';
  }

  async enroll(): Promise<void> {
    const photos: EnrollmentPhoto[] = this.challengePoses.map((pose) => ({
      pose,
      photo: this.capturedPhotos[pose] ?? '',
    }));
    if (
      !this.challengeId ||
      photos.length !== 5 ||
      photos.some((photo) => !photo.photo)
    ) {
      this.error = 'Complete all five camera challenge steps first.';
      return;
    }

    this.busy = true;
    this.error = '';
    try {
      await this.auth.enrollMyPhotos(this.challengeId, photos);
      this.enrolled = true;
      this.resetCapture();
    } catch (error) {
      this.resetCapture();
      this.showError(error);
    } finally {
      this.busy = false;
      this.changeDetector.markForCheck();
    }
  }

  restartEnrollment(): void {
    this.resetCapture();
    this.error = '';
  }

  async selectPeriod(periodId: string): Promise<void> {
    this.selectedPeriodId = periodId;
    try {
      const period = this.calendarItems.find((item) => item.id === periodId);
      this.attendance = await this.auth.myAttendance(
        period?.starts_on,
        period?.ends_on,
      );
    } catch (error) {
      this.showError(error);
    } finally {
      this.changeDetector.markForCheck();
    }
  }

  get completedAttendance(): StudentAttendanceRecord[] {
    return this.attendance.filter((record) => record.status !== 'pending');
  }

  get attendancePercentage(): number {
    const completed = this.completedAttendance;
    return completed.length
      ? Math.round(
          (completed.filter((record) => record.status === 'present').length /
            completed.length) *
            100,
        )
      : 0;
  }

  get currentPose(): EnrollmentPose | undefined {
    return this.challengePoses[this.currentStep];
  }

  get currentDirection(): string {
    return this.currentPose ? this.photoDirections[this.currentPose] : '';
  }

  get poseIcon(): string {
    switch (this.currentPose) {
      case 'left': return '←';
      case 'right': return '→';
      case 'down': return '↓';
      case 'up': return '↑';
      case 'center': return '○';
      default: return '';
    }
  }

  get lightingMessage(): string {
    switch (this.lightingState()) {
      case 'dim': return 'Move to brighter, even light and avoid backlighting.';
      case 'overexposed': return 'The frame is too bright. Move out of direct light.';
      case 'ready': return 'Good light. Keep your face centered inside the oval.';
      case 'unavailable': return 'Lighting check unavailable. Restart camera capture.';
      default: return 'Checking camera light…';
    }
  }

  get completedPoses(): EnrollmentPose[] {
    return this.challengePoses.slice(0, this.currentStep);
  }

  get canSubmitPhotos(): boolean {
    return !this.busy &&
      !this.photoChecking &&
      this.currentStep === 5 &&
      this.challengePoses.every((pose) => Boolean(this.capturedPhotos[pose]));
  }

  exit(): void {
    this.onExit.emit();
  }

  private async loadAttendance(): Promise<void> {
    const currentPeriod = this.calendarItems.find(
      (item) => item.kind === 'academic_year' &&
        item.starts_on <= new Date().toISOString().slice(0, 10) &&
        item.ends_on >= new Date().toISOString().slice(0, 10),
    );
    if (currentPeriod) this.selectedPeriodId = currentPeriod.id;
    const period = this.calendarItems.find(
      (item) => item.id === this.selectedPeriodId,
    );
    this.attendance = await this.auth.myAttendance(
      period?.starts_on,
      period?.ends_on,
    );
  }

  private showError(error: unknown): void {
    if (error instanceof DOMException) {
      switch (error.name) {
        case 'NotAllowedError':
          this.error = 'Camera permission is blocked. Allow camera access in your browser settings, then try again.';
          break;
        case 'NotFoundError':
          this.error = 'No camera was found. Connect a camera and try again.';
          break;
        case 'NotReadableError':
          this.error = 'The camera is busy in another app. Close it there and try again.';
          break;
        default:
          this.error = error.message;
      }
      this.changeDetector.markForCheck();
      return;
    }
    this.error = error instanceof Error ? error.message : 'Student request failed.';
    this.changeDetector.markForCheck();
  }

  private async waitForFirstFrame(video: HTMLVideoElement): Promise<void> {
    const deadline = Date.now() + 5000;
    while (
      (video.readyState < 2 || !video.videoWidth || !video.videoHeight) &&
      Date.now() < deadline
    ) {
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    if (video.readyState < 2 || !video.videoWidth || !video.videoHeight) {
      throw new Error('The camera started but did not provide a video frame. Check camera access and try again.');
    }
  }

  private startLightingMonitor(video: HTMLVideoElement): void {
    this.stopLightingMonitor();
    const canvas = document.createElement('canvas');
    canvas.width = 96;
    canvas.height = 72;
    const context = canvas.getContext('2d', { willReadFrequently: true });
    if (!context) throw new Error('Could not start the camera lighting check.');

    const check = (): void => {
      if (!video.videoWidth || !video.videoHeight) return;
      const cropWidth = video.videoWidth * 0.55;
      const cropHeight = video.videoHeight * 0.7;
      const cropX = (video.videoWidth - cropWidth) / 2;
      const cropY = (video.videoHeight - cropHeight) / 2;
      try {
        context.drawImage(
          video,
          cropX,
          cropY,
          cropWidth,
          cropHeight,
          0,
          0,
          canvas.width,
          canvas.height,
        );
        this.lightingState.set(assessLighting(
          context.getImageData(0, 0, canvas.width, canvas.height).data,
        ));
      } catch (error) {
        this.stopLightingMonitor();
        this.lightingState.set('unavailable');
        this.showError(error);
      }
    };

    check();
    this.lightingHandle = setInterval(check, 500);
  }

  private stopLightingMonitor(): void {
    if (this.lightingHandle !== null) {
      clearInterval(this.lightingHandle);
      this.lightingHandle = null;
    }
  }

  private capturePhoto(video: HTMLVideoElement): Promise<string> {
    const canvas = document.createElement('canvas');
    const scale = Math.min(1, 720 / video.videoWidth, 720 / video.videoHeight);
    canvas.width = Math.round(video.videoWidth * scale);
    canvas.height = Math.round(video.videoHeight * scale);
    const context = canvas.getContext('2d');
    if (!context) return Promise.reject(new Error('Could not access the camera capture canvas.'));
    context.drawImage(video, 0, 0, canvas.width, canvas.height);

    return new Promise((resolve, reject) => {
      canvas.toBlob((blob) => {
        if (!blob) {
          reject(new Error('Could not encode the camera image. Please try again.'));
          return;
        }
        const reader = new FileReader();
        reader.onload = () => {
          if (typeof reader.result === 'string') resolve(reader.result);
          else reject(new Error('Could not read the captured camera image.'));
        };
        reader.onerror = () => reject(new Error('Could not read the captured camera image.'));
        reader.readAsDataURL(blob);
      }, 'image/jpeg', 0.84);
    });
  }

  private resetCapture(): void {
    this.stopCamera();
    this.challengeId = '';
    this.challengePoses = [];
    this.currentStep = 0;
    this.capturedPhotos = {};
    this.pendingPhoto = '';
    this.photoChecking = false;
  }

  private stopCamera(): void {
    this.stopLightingMonitor();
    this.cameraStream?.getTracks().forEach((track) => track.stop());
    this.cameraStream = null;
    if (this.camera) this.camera.nativeElement.srcObject = null;
    this.cameraActive = false;
    this.lightingState.set('checking');
  }
}
