import { describe, expect, it } from 'vitest';
import { assessLighting } from './lighting_quality';
import { TestBed } from '@angular/core/testing';
import { FirebaseAuthService } from '../app/firebase_auth.service';
import { StudentPanel } from './student_panel_component';

function frame(r: number, g: number, b: number, count = 20): Uint8ClampedArray {
  const pixels = new Uint8ClampedArray(count * 4);
  for (let index = 0; index < pixels.length; index += 4) {
    pixels[index] = r;
    pixels[index + 1] = g;
    pixels[index + 2] = b;
    pixels[index + 3] = 255;
  }
  return pixels;
}

describe('assessLighting', () => {
  it('asks for more light when the guide area is too dark', () => {
    expect(assessLighting(frame(20, 20, 20))).toBe('dim');
  });

  it('accepts a normally lit guide area', () => {
    expect(assessLighting(frame(110, 125, 140))).toBe('ready');
  });

  it('warns when the guide area is overexposed', () => {
    expect(assessLighting(frame(255, 255, 255))).toBe('overexposed');
  });

  it('waits when there are no pixels to assess', () => {
    expect(assessLighting(new Uint8ClampedArray())).toBe('checking');
  });
});

describe('StudentPanel', () => {
  it('shows the signed-in student profile in a closed dropdown', async () => {
    await TestBed.configureTestingModule({
      imports: [StudentPanel],
      providers: [{
        provide: FirebaseAuthService,
        useValue: {
          myProfile: () => ({
            id: 'student-1',
            name: 'Asha Reddy',
            roll_no: '1',
            class_name: 'CSE',
            department: 'Computing',
            semester: '3',
            email: 'asha@example.com',
          }),
          myEnrollmentStatus: () => ({ enrolled: true, photo_count: 5 }),
          myAcademicCalendar: () => [],
          myAttendance: () => [],
        },
      }],
    }).compileComponents();

    const fixture = TestBed.createComponent(StudentPanel);
    fixture.componentInstance.profile = {
      id: 'student-1',
      name: 'Asha Reddy',
      roll_no: '1',
      class_name: 'CSE',
      department: 'Computing',
      semester: '3',
      email: 'asha@example.com',
    };
    fixture.detectChanges();

    const profileDropdown = (
      fixture.nativeElement as HTMLElement
    ).querySelector('details.profile-section') as HTMLDetailsElement | null;
    expect(profileDropdown?.open).toBe(false);
    profileDropdown?.querySelector('summary')?.click();
    expect(profileDropdown?.open).toBe(true);
    expect(fixture.nativeElement.textContent).toContain('Asha Reddy');
    expect(fixture.nativeElement.textContent).toContain('asha@example.com');
    expect(fixture.nativeElement.textContent).toContain('Computing');
  });
});
