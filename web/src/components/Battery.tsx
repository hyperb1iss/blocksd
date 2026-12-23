import type { Device } from '../lib/types';
import { Icon } from './Icon';

const CELLS = 5;

export function Battery({ device }: { device: Device }) {
  const level = Math.max(0, Math.min(100, device.battery_level));
  const filled = Math.max(level > 0 ? 1 : 0, Math.round((level / 100) * CELLS));
  return (
    <span
      className={level < 20 && !device.battery_charging ? 'battery low' : 'battery'}
      role="img"
      aria-label={`${level}% battery${device.battery_charging ? ', charging' : ''}`}
    >
      <span className="battery-cells">
        {Array.from({ length: CELLS }, (_, index) => (
          <i key={index} className={index < filled ? 'filled' : undefined} />
        ))}
      </span>
      {level}%{device.battery_charging && <Icon name="bolt" />}
    </span>
  );
}
