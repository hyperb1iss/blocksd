import assert from 'node:assert/strict';
import { test } from 'node:test';
import { paintSurface } from './surface.ts';

type Cell = { x: number; y: number; height: number; color: number[] };

/** Paint one block at one pixel per unit and return its rounded cells in drawing order. */
function cells(blockType: string, light: Uint8Array | null): Cell[] {
  const drawn: Cell[] = [];
  const ctx = {
    fillStyle: '',
    setTransform() {},
    clearRect() {},
    beginPath() {},
    fillRect() {},
    arc() {},
    stroke() {},
    fill() {},
    roundRect(x: number, y: number, _width: number, height: number) {
      const color = [...this.fillStyle.matchAll(/\d+/g)].map(Number);
      drawn.push({ x, y, height, color });
    },
  };
  paintSurface(ctx as unknown as CanvasRenderingContext2D, blockType, 1, {
    lit: false,
    elapsed: 0,
    now: 0,
    marks: [],
    light,
    buttons: new Set(),
  });
  return drawn;
}
const brightness = (color: number[]) => color.reduce((sum, channel) => sum + channel, 0);

test('the 24 colors of a LUMI run up the keyboard from C', () => {
  // Each key gets its own red value, so the drawing shows which color it used.
  const light = new Uint8Array(24 * 3);
  for (let note = 0; note < 24; note++) light.set([255, note * 10, 0], note * 3);
  const keys = cells('lumi_keys', light)
    .map(({ x, height, color }) => ({ x, note: color[1]! / 10, white: height > 2 }))
    .sort((a, b) => a.x - b.x);
  assert.deepEqual(
    keys.filter(key => key.white).map(key => key.note),
    [0, 2, 4, 5, 7, 9, 11, 12, 14, 16, 17, 19, 21, 23],
  );
  assert.deepEqual(
    keys.filter(key => !key.white).map(key => key.note),
    [1, 3, 6, 8, 10, 13, 15, 18, 20, 22],
  );
});

test('a Lightpad is drawn row by row from its top left', () => {
  const light = new Uint8Array(225 * 3);
  light.set([255, 0, 0], 0);
  light.set([0, 255, 0], 14 * 3);
  light.set([0, 0, 255], 210 * 3);
  const pads = cells('lightpad_m', light);
  const [red, green, blue] = [pads[0]!, pads[14]!, pads[210]!];
  assert.deepEqual(
    [red.color, green.color, blue.color],
    [
      [255, 0, 0],
      [0, 255, 0],
      [0, 0, 255],
    ],
  );
  assert.ok(green.x > red.x && green.y === red.y);
  assert.ok(blue.y > red.y && blue.x === red.x);
});

test('dim light never looks darker than no light', () => {
  const [unlit] = cells('lightpad_m', null);
  for (const channel of [0, 1, 2])
    for (let value = 0; value < 256; value += 8) {
      const light = new Uint8Array(225 * 3);
      light[channel] = value;
      const [pad] = cells('lightpad_m', light);
      assert.ok(brightness(pad!.color) >= brightness(unlit!.color) - 1);
    }
});
