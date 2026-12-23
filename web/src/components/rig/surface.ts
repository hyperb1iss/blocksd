import { shapeOf } from '../../lib/rig.ts';

type RGB = readonly [number, number, number];
const PURPLE: RGB = [225, 53, 255];
const CYAN: RGB = [128, 255, 234];
const WHITE: RGB = [245, 255, 253];
const VIOLET: RGB = [122, 26, 170];
const OFF: RGB = [34, 28, 52];
const BLACK_KEY: RGB = [18, 14, 28];

const GRID = 15;
const WAVE_LENGTH = 13;
const WAVE_SPEED = 6.5;
const TRAIL_MS = 700;
/** Semitones of the white keys from C, where a LUMI's 24 colors begin. */
const WHITE_NOTES = [0, 2, 4, 5, 7, 9, 11];

/** One finger on the surface, or the fading mark it left behind. */
export interface Mark {
  x: number;
  y: number;
  z: number;
  /** When the finger moved on; null while it is still down here. */
  released: number | null;
}
export interface SurfaceState {
  lit: boolean;
  /** Milliseconds since this block was selected. */
  elapsed: number;
  now: number;
  marks: Mark[];
  /** RGB888 colors on the block, one per pad or key, or null when blocksd is not lighting it. */
  light: Uint8Array | null;
  /** Protocol button indexes that are held down. */
  buttons: ReadonlySet<number>;
}

const mix = (from: RGB, to: RGB, amount: number): RGB => {
  const t = Math.max(0, Math.min(1, amount));
  return [
    from[0] + (to[0] - from[0]) * t,
    from[1] + (to[1] - from[1]) * t,
    from[2] + (to[2] - from[2]) * t,
  ];
};
const css = (color: RGB) =>
  `rgb(${Math.round(color[0])} ${Math.round(color[1])} ${Math.round(color[2])})`;

/** Square rings leaving the center: a cyan front, then purple cooling to violet. */
function wave(distance: number, { lit, elapsed }: SurfaceState): RGB {
  if (!lit) return OFF;
  const travelled = (elapsed / 1000) * WAVE_SPEED - distance;
  if (travelled < 0) return OFF;
  const behind = travelled % WAVE_LENGTH;
  if (behind < 1) return CYAN;
  return mix(PURPLE, VIOLET, (behind - 3) / (WAVE_LENGTH - 4));
}

/** The real color of one pad or key. Dim light adds to the unlit material, so it never darkens it. */
function shown(light: Uint8Array, index: number, unlit: RGB = OFF): RGB {
  const color: RGB = [light[index * 3] ?? 0, light[index * 3 + 1] ?? 0, light[index * 3 + 2] ?? 0];
  const material = 1 - Math.max(...color) / 255;
  return [
    color[0] + unlit[0] * material,
    color[1] + unlit[1] * material,
    color[2] + unlit[2] * material,
  ];
}

/** A cell near a finger, or cooling where one was. `closeness` is 1 right under it. */
function touched(color: RGB, mark: Mark, closeness: number, now: number): RGB {
  const fade = mark.released === null ? 1 : 1 - (now - mark.released) / TRAIL_MS;
  const heat = closeness * fade;
  const hot = mark.released === null ? mix(CYAN, WHITE, heat) : mix(PURPLE, CYAN, heat);
  return mix(color, hot, Math.min(1, heat * 2.2));
}

function box(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  width: number,
  height: number,
  radius: number | number[],
  color: RGB,
) {
  ctx.fillStyle = css(color);
  ctx.beginPath();
  ctx.roundRect(x, y, width, height, radius);
  ctx.fill();
}

function paintPad(ctx: CanvasRenderingContext2D, state: SurfaceState) {
  const inset = 0.17;
  const pitch = (2 - inset * 2) / GRID;
  const size = pitch * 0.76;
  const touching = state.marks.length > 0;
  for (let row = 0; row < GRID; row++) {
    for (let column = 0; column < GRID; column++) {
      const distance = Math.max(Math.abs(column - 7), Math.abs(row - 7));
      let color = state.light ? shown(state.light, row * GRID + column) : wave(distance, state);
      if (touching && !state.light) color = mix(OFF, color, 0.25);
      for (const mark of state.marks) {
        const reach = 1.1 + mark.z * 3.2;
        const gap = Math.hypot(column - mark.x * (GRID - 1), row - mark.y * (GRID - 1));
        if (gap > reach) continue;
        color = touched(color, mark, 1 - gap / reach, state.now);
      }
      box(
        ctx,
        inset + column * pitch + (pitch - size) / 2,
        inset + row * pitch + (pitch - size) / 2,
        size,
        size,
        size * 0.2,
        color,
      );
    }
  }
}

function paintKeys(ctx: CanvasRenderingContext2D, state: SurfaceState, rounded: boolean) {
  const left = 0.16;
  const top = 0.44;
  const bottom = 2.84;
  const pitch = (6 - left * 2) / 14;
  const radius = rounded ? pitch * 0.42 : [0.02, 0.02, 0.07, 0.07];
  for (let key = 0; key < 14; key++) {
    const note = Math.floor(key / 7) * 12 + WHITE_NOTES[key % 7]!;
    let color = state.light ? shown(state.light, note) : wave(Math.abs(key - 6.5), state);
    if (state.marks.length > 0 && !state.light) color = mix(OFF, color, 0.25);
    for (const mark of state.marks) {
      const gap = Math.abs(key - Math.min(13, Math.floor(mark.x * 14))) / (1 + mark.z * 1.5);
      if (gap < 1) color = touched(color, mark, 1 - gap, state.now);
    }
    box(ctx, left + key * pitch + 0.02, top, pitch - 0.04, bottom - top, radius, color);
  }
  const width = pitch * 0.62;
  for (let key = 0; key < 13; key++) {
    if (key % 7 === 2 || key % 7 === 6) continue;
    const x = left + (key + 1) * pitch - width / 2;
    const height = (bottom - top) * 0.6;
    ctx.fillStyle = '#0a0812';
    ctx.fillRect(x - 0.035, top - 0.01, width + 0.07, height + 0.045);
    const note = Math.floor(key / 7) * 12 + WHITE_NOTES[key % 7]! + 1;
    const glow = wave(Math.abs(key - 6) + 0.5, state);
    box(
      ctx,
      x,
      top,
      width,
      height,
      rounded ? width * 0.42 : [0.02, 0.02, 0.05, 0.05],
      state.light
        ? shown(state.light, note, BLACK_KEY)
        : state.lit
          ? mix(BLACK_KEY, glow, 0.38)
          : BLACK_KEY,
    );
  }
}

function paintButton(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  radius: number,
  held: boolean,
  state: SurfaceState,
) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, Math.PI * 2);
  ctx.lineWidth = 0.022;
  ctx.strokeStyle = css(held ? CYAN : state.lit ? mix(OFF, PURPLE, 0.7) : [66, 56, 92]);
  ctx.stroke();
  if (held) {
    ctx.fillStyle = css(CYAN);
    ctx.fill();
  }
}

function paintControl(ctx: CanvasRenderingContext2D, state: SurfaceState) {
  for (let led = 0; led < GRID; led++)
    box(ctx, 0.2 + led * 0.107, 0.13, 0.08, 0.05, 0.012, wave(Math.abs(led - 7), state));
  for (let button = 0; button < 10; button++)
    paintButton(
      ctx,
      0.2 + (button % 5) * 0.4,
      button < 5 ? 0.42 : 0.79,
      0.11,
      state.buttons.has(button),
      state,
    );
}

/** Draw one block at `unit` pixels per block unit. Returns whether it is still moving. */
export function paintSurface(
  ctx: CanvasRenderingContext2D,
  blockType: string,
  unit: number,
  state: SurfaceState,
): boolean {
  const { width, height } = shapeOf(blockType);
  ctx.setTransform(unit, 0, 0, unit, 0, 0);
  ctx.clearRect(0, 0, width, height);
  if (blockType === 'lumi_keys' || blockType === 'seaboard') {
    paintKeys(ctx, state, blockType === 'seaboard');
    if (blockType === 'lumi_keys')
      for (let button = 0; button < 3; button++)
        paintButton(ctx, 0.26 + button * 0.3, 0.24, 0.075, state.buttons.has(button), state);
  } else if (width === 2 && height === 1) paintControl(ctx, state);
  else paintPad(ctx, state);
  // These two have a single mode button that the drawing has no place for, so the rim lights.
  if (state.buttons.size > 0 && (blockType === 'seaboard' || (width === 2 && height === 2))) {
    ctx.beginPath();
    ctx.roundRect(0.08, 0.08, width - 0.16, height - 0.16, 0.05);
    ctx.lineWidth = 0.035;
    ctx.strokeStyle = css(CYAN);
    ctx.stroke();
  }
  return (state.lit && !state.light) || state.marks.length > 0;
}

/** Drop marks whose trail has finished fading. */
export const liveMarks = (marks: Mark[], now: number): Mark[] =>
  marks.filter(mark => mark.released === null || now - mark.released < TRAIL_MS);
