export type LightingState =
  | 'checking'
  | 'dim'
  | 'overexposed'
  | 'ready'
  | 'unavailable';

export function assessLighting(pixels: Uint8ClampedArray): LightingState {
  if (!pixels.length) return 'checking';

  let luminanceTotal = 0;
  let clippedPixels = 0;
  const pixelCount = pixels.length / 4;
  for (let index = 0; index < pixels.length; index += 4) {
    const luminance =
      0.2126 * pixels[index] +
      0.7152 * pixels[index + 1] +
      0.0722 * pixels[index + 2];
    luminanceTotal += luminance;
    if (luminance >= 250) clippedPixels += 1;
  }

  const averageLuminance = luminanceTotal / pixelCount;
  if (averageLuminance < 45) return 'dim';
  if (averageLuminance > 220 || clippedPixels / pixelCount > 0.35) {
    return 'overexposed';
  }
  return 'ready';
}
