import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { FirebaseAuthService } from '../app/firebase_auth.service';
import { fitCameraResolution, TeacherPanel } from './teacher_panel_component';

describe('TeacherPanel', () => {
  it('uses the camera maximum within the eight-megapixel processing limit', () => {
    expect(fitCameraResolution(1280, 720)).toEqual({
      width: 1280,
      height: 720,
    });

    const resolution = fitCameraResolution(3840, 2160);
    expect(resolution.width * resolution.height).toBeLessThanOrEqual(8_000_000);
    expect(resolution.width * resolution.height).toBeGreaterThan(7_900_000);
  });

  it('rejects invalid camera capability dimensions', () => {
    expect(() => fitCameraResolution(0, 0)).toThrow(
      'Camera capabilities must report positive pixel dimensions.',
    );
  });

  it('shows only students not marked present and searches within them', async () => {
    await TestBed.configureTestingModule({
      imports: [TeacherPanel],
      providers: [{ provide: FirebaseAuthService, useValue: {} }],
    }).compileComponents();

    const fixture = TestBed.createComponent(TeacherPanel);
    const component = fixture.componentInstance;
    component.results = [
      {
        student_id: 'present',
        name: 'Asha',
        roll_no: '1',
        status: 'present',
        matched_slots: 0,
        confidence: 1,
      },
      {
        student_id: 'pending',
        name: 'Ravi',
        roll_no: '2',
        status: 'pending',
        matched_slots: 0,
        confidence: 0,
      },
      {
        student_id: 'review',
        name: 'Mina',
        roll_no: '3',
        status: 'review',
        matched_slots: 0,
        confidence: 0,
      },
    ];

    expect(component.filteredResults.map((student) => student.student_id)).toEqual([
      'pending',
      'review',
    ]);

    component.search = 'mina';
    expect(component.filteredResults.map((student) => student.student_id)).toEqual([
      'review',
    ]);
  });
});
