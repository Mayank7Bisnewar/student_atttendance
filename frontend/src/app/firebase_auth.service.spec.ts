import { describe, expect, it } from 'vitest';
import { formatApiErrorDetail } from './firebase_auth.service';

describe('formatApiErrorDetail', () => {
  it('keeps plain backend error messages unchanged', () => {
    expect(formatApiErrorDetail('Student email is required.')).toBe(
      'Student email is required.',
    );
  });

  it('formats FastAPI validation errors with their field names', () => {
    expect(
      formatApiErrorDetail([
        { loc: ['body', 'class_name'], msg: 'Field required' },
        { loc: ['body', 'email'], msg: 'Field required' },
      ]),
    ).toBe('class_name: Field required; email: Field required');
  });
});
