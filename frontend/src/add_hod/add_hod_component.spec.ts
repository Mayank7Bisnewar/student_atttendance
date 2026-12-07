import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';
import { FirebaseAuthService } from '../app/firebase_auth.service';
import { AddHod } from './add_hod_component';

describe('AddHod', () => {
  it('renders department heads after the async list request completes', async () => {
    const hods = [
      {
        id: 'hod-1',
        name: 'Asha Rao',
        email: 'asha@example.com',
        department: 'CSE',
      },
    ];
    const listHods = vi.fn(async () => hods);

    await TestBed.configureTestingModule({
      imports: [AddHod],
      providers: [
        {
          provide: FirebaseAuthService,
          useValue: { listHods },
        },
      ],
    }).compileComponents();

    const fixture = TestBed.createComponent(AddHod);
    const markForCheck = vi.spyOn(fixture.componentInstance['changeDetector'], 'markForCheck');
    await fixture.componentInstance.ngOnInit();
    fixture.detectChanges();

    expect(markForCheck).toHaveBeenCalled();
    expect((fixture.nativeElement as HTMLElement).textContent).toContain('asha@example.com');
  });
});
