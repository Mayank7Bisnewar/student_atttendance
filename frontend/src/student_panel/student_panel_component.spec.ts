import { describe, expect, it } from 'vitest';
import { assessLighting } from './lighting_quality';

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
