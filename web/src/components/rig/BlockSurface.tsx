import { useEffect, useRef } from 'react';
import { useBlocksd } from '../../hooks/useBlocksd';
import { shapeOf } from '../../lib/rig';
import type { Device } from '../../lib/types';
import { liveMarks, type Mark, paintSurface } from './surface';

/** Where the wave rests when motion is reduced. */
const STILL_MS = 1400;

/**
 * A drawing of one block. The wave marks the selected block and is not a
 * readback of its LEDs; touches and button presses are live.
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
  const { subscribe } = useBlocksd();
  const canvas = useRef<HTMLCanvasElement>(null);
  const { uid, block_type: blockType } = device;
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
        buttons,
      });
      if (moving && !(still.matches && marks.length === 0)) schedule();
    };
    const schedule = () => {
      frame ||= requestAnimationFrame(draw);
    };
    schedule();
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
      unsubscribe();
      cancelAnimationFrame(frame);
    };
  }, [subscribe, uid, blockType, width, height, unit, lit]);
  return <canvas ref={canvas} />;
}
