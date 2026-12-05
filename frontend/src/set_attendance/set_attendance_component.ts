import { Component, OnInit, inject, output } from "@angular/core";
import { FormsModule } from "@angular/forms";
import { CommonModule } from "@angular/common";
import {
    Account,
    AttendanceResult,
    AttendanceSession,
    FirebaseAuthService,
    TeacherAccount,
    TimetablePeriod,
    WeeklyTimetable,
} from "../app/firebase_auth.service";

@Component({
    selector: "set_attendance",
    imports: [FormsModule, CommonModule],
    standalone:true,
    styleUrl: "set_attendance_component.scss",
    templateUrl: "set_attendance_component.html"
})

export class SetAttendance implements OnInit {
    private readonly auth = inject(FirebaseAuthService);

    onTeaBack = output<void>();
    onTeaExit = output<void>();

    selectedSubject = "CC";
    selectedDate = new Date().toISOString().slice(0, 10);
    startTime = "09:00";
    endTime = "10:00";
    cameraId = "";
    error = "";
    notice = "";
    sessions: AttendanceSession[] = [];
    results: AttendanceResult[] = [];
    selectedResultsSession: AttendanceSession | null = null;
    account: Account | null = null;
    teachers: TeacherAccount[] = [];
    timetables: WeeklyTimetable[] = [];
    assignments: Record<string, { subjectId: string; teacherId: string; cameraId: string }> = {};
    timetableName = "School timetable";
    timetableStartsOn = this.localDate();
    timetableEndsOn = "";
    timetableTimezone = "Asia/Kolkata";
    timetableHolidays = "";
    timetableWeekdays = [0, 1, 2, 3, 4, 5];
    editingTimetableId: string | null = null;
    timetablePeriods: TimetablePeriod[] = [
        { starts_at: "10:15", ends_at: "11:15" },
        { starts_at: "11:15", ends_at: "12:15" },
        { starts_at: "12:15", ends_at: "13:00" },
        { starts_at: "14:00", ends_at: "15:00" },
        { starts_at: "15:00", ends_at: "16:00" },
        { starts_at: "16:00", ends_at: "17:00" },
    ];
    readonly weekdayOptions = [
        { value: 0, label: "Monday" },
        { value: 1, label: "Tuesday" },
        { value: 2, label: "Wednesday" },
        { value: 3, label: "Thursday" },
        { value: 4, label: "Friday" },
        { value: 5, label: "Saturday" },
        { value: 6, label: "Sunday" },
    ];

    subjects = [
        { code: 'CC', name: 'Cloud Computing' },
        { code: 'DL', name: 'Deep Learning' },
        { code: 'RM', name: 'Research Methodology' },
        { code: 'MDM', name: 'MDM' },
        { code: 'NLP', name: 'NLP' },
        { code: 'CD', name: 'Compiler Design' }
    ];

    async ngOnInit(): Promise<void> {
        try {
            this.account = await this.auth.session();
            [this.sessions, this.timetables] = await Promise.all([
                this.auth.listSessions(),
                this.account.role === "hod" ? Promise.resolve([]) : this.auth.listTimetables(),
            ]);
            this.refreshAssignments();
            if (this.account.role === "admin") {
                this.teachers = await this.auth.listTeachers();
            }
        } catch (error) {
            this.showError(error, "Could not load sessions.");
        }
    }

    async store(): Promise<void> {
        this.error = "";
        this.notice = "";
        if (!this.selectedDate || !this.cameraId.trim()) {
            this.error = "Choose a date and enter a configured camera ID.";
            return;
        }

        const startsAt = new Date(`${this.selectedDate}T${this.startTime}`).toISOString();
        const endsAt = new Date(`${this.selectedDate}T${this.endTime}`).toISOString();
        if (Date.parse(endsAt) <= Date.parse(startsAt)) {
            this.error = "The period end must be later than its start.";
            return;
        }

        try {
            const account = await this.auth.session();
            const session = await this.auth.createSession({
                subject_id: this.selectedSubject,
                teacher_id: account.id,
                camera_id: this.cameraId.trim(),
                starts_at: startsAt,
                ends_at: endsAt,
                active: true,
            });
            this.sessions = [session, ...this.sessions];
            this.refreshAssignments();
        } catch (error) {
            this.showError(error, "Could not schedule attendance.");
        }
    }

    async uploadTimetable(event: Event): Promise<void> {
        const input = event.target as HTMLInputElement;
        const file = input.files?.[0];
        this.error = "";
        this.notice = "";
        if (!file) return;
        if (file.size > 1_000_000) {
            this.error = "Timetable CSV must be no larger than 1 MB.";
            input.value = "";
            return;
        }

        try {
            const imported = await this.auth.importTimetable(await file.text());
            this.sessions = [...imported, ...this.sessions];
            this.refreshAssignments();
            this.notice = `Imported ${imported.length} lecture periods.`;
        } catch (error) {
            this.showError(error, "Could not import timetable.");
        } finally {
            input.value = "";
        }
    }

    async saveTimetable(): Promise<void> {
        this.error = "";
        this.notice = "";
        const holidays = this.timetableHolidays
            .split(",")
            .map((holiday) => holiday.trim())
            .filter(Boolean);
        const payload = {
            name: this.timetableName.trim(),
            starts_on: this.timetableStartsOn,
            ends_on: this.timetableEndsOn || null,
            timezone: this.timetableTimezone.trim(),
            weekdays: this.timetableWeekdays,
            holidays,
            periods: this.timetablePeriods,
        };
        try {
            const timetable = this.editingTimetableId
                ? await this.auth.updateTimetable(this.editingTimetableId, payload)
                : await this.auth.createTimetable(payload);
            this.timetables = [
                timetable,
                ...this.timetables.filter((item) => item.id !== timetable.id),
            ];
            this.sessions = await this.auth.listSessions();
            this.refreshAssignments();
            this.notice = "Recurring timetable saved.";
        } catch (error) {
            this.showError(error, "Could not save recurring timetable.");
        }
    }

    editTimetable(timetable: WeeklyTimetable): void {
        this.editingTimetableId = timetable.id;
        this.timetableName = timetable.name;
        this.timetableStartsOn = timetable.starts_on;
        this.timetableEndsOn = timetable.ends_on ?? "";
        this.timetableTimezone = timetable.timezone;
        this.timetableWeekdays = [...timetable.weekdays];
        this.timetableHolidays = timetable.holidays.join(", ");
        this.timetablePeriods = timetable.periods.map((period) => ({
            starts_at: period.starts_at.slice(0, 5),
            ends_at: period.ends_at.slice(0, 5),
        }));
    }

    newTimetable(): void {
        this.editingTimetableId = null;
        this.timetableName = "School timetable";
        this.timetableStartsOn = this.localDate();
        this.timetableEndsOn = "";
        this.timetableTimezone = "Asia/Kolkata";
        this.timetableWeekdays = [0, 1, 2, 3, 4, 5];
        this.timetableHolidays = "";
        this.timetablePeriods = [
            { starts_at: "10:15", ends_at: "11:15" },
            { starts_at: "11:15", ends_at: "12:15" },
            { starts_at: "12:15", ends_at: "13:00" },
            { starts_at: "14:00", ends_at: "15:00" },
            { starts_at: "15:00", ends_at: "16:00" },
            { starts_at: "16:00", ends_at: "17:00" },
        ];
    }

    toggleWeekday(day: number, event: Event): void {
        const checked = (event.target as HTMLInputElement).checked;
        this.timetableWeekdays = checked
            ? [...new Set([...this.timetableWeekdays, day])].sort()
            : this.timetableWeekdays.filter((value) => value !== day);
    }

    async removeTimetable(timetable: WeeklyTimetable): Promise<void> {
        this.error = "";
        this.notice = "";
        try {
            await this.auth.deleteTimetable(timetable.id);
            this.timetables = this.timetables.filter((item) => item.id !== timetable.id);
            this.sessions = await this.auth.listSessions();
            if (this.editingTimetableId === timetable.id) {
                this.newTimetable();
            }
            this.notice = "Recurring timetable deleted.";
        } catch (error) {
            this.showError(error, "Could not delete timetable.");
        }
    }

    isUnassigned(session: AttendanceSession): boolean {
        return !session.subject_id || !session.teacher_id;
    }

    assignmentFor(session: AttendanceSession): { subjectId: string; teacherId: string; cameraId: string } {
        return this.assignments[session.id] ??= {
            subjectId: session.subject_id ?? "",
            teacherId: session.teacher_id ?? "",
            cameraId: session.camera_id ?? "",
        };
    }

    async assignSession(session: AttendanceSession): Promise<void> {
        const assignment = this.assignmentFor(session);
        const teacherId = this.account?.role === "teacher"
            ? this.account.id
            : assignment.teacherId;
        if (!assignment.subjectId || !teacherId || !assignment.cameraId.trim()) {
            this.error = "Choose a subject and teacher, and enter a configured camera ID.";
            return;
        }
        try {
            const updated = await this.auth.updateSession(session.id, {
                subject_id: assignment.subjectId,
                teacher_id: teacherId,
                camera_id: assignment.cameraId.trim(),
                starts_at: session.starts_at,
                ends_at: session.ends_at,
                active: true,
                timetable_id: session.timetable_id ?? null,
                period_number: session.period_number ?? null,
            });
            this.sessions = this.sessions.map((item) => item.id === updated.id ? updated : item);
            this.notice = "Session assigned and scheduled.";
        } catch (error) {
            this.showError(error, "Could not assign session.");
        }
    }

    async viewResults(session: AttendanceSession): Promise<void> {
        this.error = "";
        this.results = [];
        this.selectedResultsSession = session;
        try {
            this.results = await this.auth.sessionResults(session.id);
        } catch (error) {
            this.showError(error, "Could not load attendance results.");
        }
    }

    async markPresent(session: AttendanceSession, studentId: string): Promise<void> {
        this.error = "";
        this.notice = "";
        try {
            await this.auth.markManualAttendance(session.id, studentId);
            this.selectedResultsSession = session;
            this.results = await this.auth.sessionResults(session.id);
            this.notice = "Manual attendance recorded.";
        } catch (error) {
            this.showError(error, "Could not record manual attendance.");
        }
    }

    private showError(error: unknown, fallback: string): void {
        this.error = error instanceof Error ? error.message : fallback;
    }

    private localDate(): string {
        const today = new Date();
        today.setMinutes(today.getMinutes() - today.getTimezoneOffset());
        return today.toISOString().slice(0, 10);
    }

    private refreshAssignments(): void {
        for (const session of this.sessions) {
            this.assignments[session.id] ??= {
                subjectId: session.subject_id ?? "",
                teacherId: session.teacher_id ?? "",
                cameraId: session.camera_id ?? "",
            };
        }
    }

    back(){
        this.onTeaBack.emit();
    }
    exit(){
        this.onTeaExit.emit();
    }
}
