import { useEffect, useRef } from 'react';
import { useBlocksd } from '../../hooks/useBlocksd';
import type { LedColorsResponse } from '../../lib/protocol';
import { shapeOf } from '../../lib/rig';
import type { Device } from '../../lib/types';
import { liveMarks, type Mark, paintSurface } from './surface';

/** Where the wave rests when motion is reduced. */
const STILL_MS = 1400;
/** Time between reads of a block's colors while it is being lit, and while it is not. */
const LIGHT_MS = 60;
const IDLE_MS = 1000;

const decode = (pixels: string) => Uint8Array.from(atob(pixels), char => char.charCodeAt(0));

/**
 * A drawing of one block. While blocksd is lighting it, the drawing shows the
 * colors on it. Otherwise a wave marks the selected block. Touches and button
 * presses are live.
 */
export function BlockSurface({
  device,
  unit,
  lit,
}: {
  device: Device;
  unit: number;
  lit: boolean;
}) {
  const { subscribe, request, connected } = useBlocksd();
  const canvas = useRef<HTMLCanvasElement>(null);
  // Outlives the effect, so selecting a block does not blank the light on it.
  const light = useRef<Uint8Array | null>(null);
  const { uid, serial, block_type: blockType } = device;
  const lightable = connected && device.ready && (device.grid_width > 0 || !!device.key_count);
  const { width, height } = shapeOf(blockType);
  useEffect(() => {
    const element = canvas.current;
    const ctx = element?.getContext('2d');
    if (!element || !ctx) return;
    const scale = window.devicePixelRatio || 1;
    element.width = Math.round(width * unit * scale);
    element.height = Math.round(height * unit * scale);
    const still = window.matchMedia('(prefers-reduced-motion: reduce)');
    const started = performance.now();
    const fingers = new Map<number, Mark>();
    const buttons = new Set<number>();
    let marks: Mark[] = [];
    let frame = 0;
    const draw = () => {
      frame = 0;
      const now = performance.now();
      marks = liveMarks(marks, now);
      const moving = paintSurface(ctx, blockType, unit * scale, {
        lit,
        elapsed: still.matches ? STILL_MS : now - started,
        now,
        marks,
        light: light.current,
        buttons,
      });
      if (moving && !(still.matches && marks.length === 0)) schedule();
    };
    const schedule = () => {
      frame ||= requestAnimationFrame(draw);
    };
    schedule();
    let reading: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    const read = async () => {
      if (!document.hidden) {
        const { pixels } = await request<LedColorsResponse>({ type: 'led_get', serial }).catch(
          () => ({
            pixels: null,
          }),
        );
        if (stopped) return;
        if (light.current || pixels) schedule();
        light.current = pixels === null ? null : decode(pixels);
      }
      reading = setTimeout(() => void read(), light.current && !still.matches ? LIGHT_MS : IDLE_MS);
    };
    if (lightable) void read();
    else light.current = null;
    const unsubscribe = subscribe(msg => {
      if (msg.type === 'button' && msg.uid === uid) {
        if (msg.action === 'press') buttons.add(msg.button_id);
        else buttons.delete(msg.button_id);
        schedule();
      }
      if (msg.type !== 'touch' || msg.uid !== uid) return;
      const now = performance.now();
      const previous = fingers.get(msg.index);
      if (previous) previous.released = now;
      // Browsers pause drawing in a hidden tab, so finished trails are dropped here too.
      marks = liveMarks(marks, now);
      fingers.delete(msg.index);
      if (msg.action !== 'end') {
        const mark = { x: msg.x, y: msg.y, z: msg.z, released: null };
        fingers.set(msg.index, mark);
        marks.push(mark);
      }
      schedule();
    });
    return () => {
      stopped = true;
      clearTimeout(reading);
      unsubscribe();
      cancelAnimationFrame(frame);
    };
  }, [subscribe, request, uid, serial, blockType, width, height, unit, lit, lightable]);
  return <canvas ref={canvas} />;
}
