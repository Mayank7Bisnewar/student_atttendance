import {
    ChangeDetectorRef,
    Component,
    OnInit,
    inject,
    output,
} from "@angular/core";
import { FormsModule } from "@angular/forms";
import { CommonModule } from "@angular/common"; // Added for *ngIf and *ngFor support
import {
    FirebaseAuthService,
    StudentAccount,
    StudentView,
} from "../app/firebase_auth.service";

@Component({
    selector: "add_student",
    standalone: true,
    templateUrl: "add_student_component.html",
    styleUrl: "add_student_component.scss",
    imports: [FormsModule, CommonModule] // Added CommonModule here
})
export class AddStudent implements OnInit {
    private readonly auth = inject(FirebaseAuthService);
    private readonly changeDetector = inject(ChangeDetectorRef);

    onStuBack = output<void>();
    onStuExit = output<void>();

    rollNo = "";
    name = "";
    fatherName = "";
    gender = "";
    age: string | number | null = "";
    branch = "";
    department = "";
    year = "";
    sem = "";
    mobileNo = "";
    email = "";
    address = "";
    error = "";
    importError = "";
    importMessage = "";
    importing = false;
    departmentLocked = false;
    assignedDepartment = "";

    editIndex = -1;

    students: StudentView[] = [];
    studentQuery = "";

    get filteredStudents(): StudentView[] {
        const query = this.studentQuery.trim().toLocaleLowerCase();
        if (!query) return this.students;
        return this.students.filter((student) =>
            [student.name, student.rollNo, student.email, student.department]
                .some((value) => value?.toLocaleLowerCase().includes(query)),
        );
    }

    async ngOnInit(): Promise<void> {
        try {
            const [account, students] = await Promise.all([
                this.auth.session(),
                this.auth.listStudents(),
            ]);
            this.departmentLocked = account.role === "hod";
            this.assignedDepartment = account.department ?? "";
            if (this.departmentLocked) this.department = this.assignedDepartment;
            this.students = students.map((student) => this.fromAccount(student));
        } catch (error) {
            this.showError(error);
        } finally {
            this.changeDetector.markForCheck();
        }
    }

    async save(): Promise<void> {
        if (this.editIndex !== -1) {
            alert("You are editing a student. Please click Update.");
            return;
        }

        try {
            const student = await this.auth.createStudent(this.profile());
            this.students.push(this.fromAccount(student));
            this.clearForm();
        } catch (error) {
            this.showError(error);
        } finally {
            this.changeDetector.markForCheck();
        }
    }

    downloadTemplate(): void {
        const headers = [
            "name", "roll_no", "class_name", "department", "email",
            "father_name", "gender", "age", "year", "semester", "mobile_no",
            "address", "status",
        ];
        const file = new Blob([`${headers.join(",")}\n`], {
            type: "text/csv;charset=utf-8",
        });
        const url = URL.createObjectURL(file);
        const link = document.createElement("a");
        link.href = url;
        link.download = "student-roster-template.csv";
        link.click();
        setTimeout(() => URL.revokeObjectURL(url));
    }

    async importStudents(event: Event): Promise<void> {
        const input = event.target as HTMLInputElement;
        const file = input.files?.[0];
        input.value = "";
        this.importError = "";
        this.importMessage = "";
        if (!file) return;
        if (!file.name.toLocaleLowerCase().endsWith(".csv")) {
            this.importError = "Choose a CSV file. The template opens in Excel and Google Sheets.";
            return;
        }
        if (file.size > 1_000_000) {
            this.importError = "The CSV file must be no larger than 1 MB.";
            return;
        }

        this.importing = true;
        try {
            const imported = await this.auth.importStudents(await file.text());
            this.students = [...this.students, ...imported.map((student) => this.fromAccount(student))];
            this.importMessage = `Imported ${imported.length} student${imported.length === 1 ? "" : "s"}.`;
        } catch (error) {
            this.importError = error instanceof Error ? error.message : "Student import failed.";
        } finally {
            this.importing = false;
            this.changeDetector.markForCheck();
        }
    }

    edit(index: number)
    {
        const student = this.students[index];

        this.editIndex = index;

        this.rollNo = String(student.rollNo);
        this.name = student.name;
        this.fatherName = student.fatherName;
        this.gender = student.gender;
        this.age = String(student.age);
        this.branch = student.branch;
        this.department = student.department ?? "";
        this.year = String(student.year);
        this.sem = String(student.sem);
        this.mobileNo = String(student.mobileNo);
        this.email = student.email;
        this.address = student.address;
    }

    async update(): Promise<void> {
        if (this.editIndex === -1) {
            alert("Please select a student to update");
            return;
        }

        try {
            const id = String(this.students[this.editIndex].id);
            const student = await this.auth.updateStudent(id, this.profile());
            this.students[this.editIndex] = {
                ...this.students[this.editIndex],
                ...this.fromAccount(student),
            };
            this.clearForm();
        } catch (error) {
            this.showError(error);
        } finally {
            this.changeDetector.markForCheck();
        }
    }

    clearForm() {
        this.rollNo = "";
        this.name = "";
        this.fatherName = "";
        this.gender = "";
        this.age = "";
        this.branch = "";
        this.department = this.departmentLocked ? this.assignedDepartment : "";
        this.year = "";
        this.sem = "";
        this.mobileNo = "";
        this.email = "";
        this.address = "";
        this.error = "";

        this.editIndex = -1;
    }

    async delete(index: number): Promise<void> {
        if (confirm("Do you want to delete this student?")) {
            try {
                await this.auth.deleteStudent(this.students[index].id);
                this.students.splice(index, 1);
            } catch (error) {
                this.showError(error);
            } finally {
                this.changeDetector.markForCheck();
            }
        }
    }

    private profile(): Omit<StudentAccount, "id"> {
        return {
            name: this.name,
            roll_no: this.rollNo,
            class_name: this.branch,
            department: this.department,
            father_name: this.fatherName,
            gender: this.gender,
            age: this.age === "" || this.age === null ? this.age : String(this.age),
            year: this.year,
            semester: this.sem,
            mobile_no: this.mobileNo,
            address: this.address,
            email: this.email,
        };
    }

    private fromAccount(student: StudentAccount): StudentView {
        return {
            id: student.id,
            rollNo: student.roll_no,
            name: student.name,
            class_name: student.class_name,
            department: student.department ?? "",
            fatherName: student.father_name ?? "",
            gender: student.gender ?? "",
            age: student.age ?? "",
            branch: student.class_name,
            year: student.year ?? "",
            sem: student.semester ?? "",
            mobileNo: student.mobile_no ?? "",
            email: student.email ?? "",
            address: student.address ?? "",
            images: [],
        };
    }

    private showError(error: unknown): void {
        this.error = error instanceof Error ? error.message : "Student request failed.";
        this.changeDetector.markForCheck();
    }

    exit() {
        this.onStuExit.emit();
    }

    back() {
        this.onStuBack.emit();
    }
}
