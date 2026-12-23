import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router';
import { deviceName } from '../../lib/format';
import { layoutRigs, shapeOf } from '../../lib/rig';
import type { Device, DeviceConnection } from '../../lib/types';
import { BlockSurface } from './BlockSurface';

const MAX_UNIT = 150;
/** Tallest the rig may get, as a share of the window, so settings stay in view. */
const MAX_HEIGHT = 0.37;
/** Space between separate USB groups, in block units. */
const GROUP_GAP = 1;

/** Every connected block, joined the way its DNA ports report. */
export function RigStage({
  devices,
  connections,
  selected,
}: {
  devices: Device[];
  connections: DeviceConnection[];
  selected?: string;
}) {
  const area = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const element = area.current;
    if (!element) return;
    const measure = () =>
      setSize({ width: element.clientWidth, height: window.innerHeight * MAX_HEIGHT });
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    window.addEventListener('resize', measure);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, []);
  const rigs = useMemo(() => layoutRigs(devices, connections), [devices, connections]);
  const gaps = GROUP_GAP * (rigs.length - 1);
  const sum = (pick: (rig: (typeof rigs)[number]) => number) =>
    rigs.reduce((total, rig) => total + pick(rig), 0);
  const across = Math.min(
    size.width / (sum(rig => rig.width) + gaps),
    size.height / Math.max(...rigs.map(rig => rig.height)),
  );
  const down = Math.min(
    size.width / Math.max(...rigs.map(rig => rig.width)),
    size.height / (sum(rig => rig.height) + gaps),
  );
  const unit = Math.floor(Math.min(MAX_UNIT, Math.max(across, down)));
  return (
    <nav className="stage" aria-label="connected blocks">
      <div
        ref={area}
        className="rigs"
        style={
          {
            '--unit': `${unit}px`,
            flexDirection: down > across ? 'column' : 'row',
            gap: unit * GROUP_GAP,
          } as React.CSSProperties
        }
      >
        {unit > 0 &&
          rigs.map(rig => (
            <div
              className="rig"
              key={rig.placements[0]?.device.serial}
              style={{ width: rig.width * unit, height: rig.height * unit }}
            >
              {rig.placements.map(({ device, x, y, width, height, rotation }) => {
                const natural = shapeOf(device.block_type);
                const active = device.serial === selected;
                return (
                  <Link
                    key={device.serial}
                    to={`/device/${encodeURIComponent(device.serial)}`}
                    className={device.silent ? 'block silent' : 'block'}
                    aria-label={
                      device.silent ? `${deviceName(device)}, not answering` : deviceName(device)
                    }
                    aria-current={active ? 'true' : undefined}
                    title={deviceName(device)}
                    style={{
                      width: natural.width * unit,
                      height: natural.height * unit,
                      left: (x + (width - natural.width) / 2) * unit,
                      top: (y + (height - natural.height) / 2) * unit,
                      rotate: `${rotation * 90}deg`,
                    }}
                  >
                    <BlockSurface device={device} unit={unit} lit={active && device.ready} />
                  </Link>
                );
              })}
              {rig.pins.map(pin => (
                <i
                  key={`${pin.x}:${pin.y}`}
                  className={pin.vertical ? 'pin vertical' : 'pin'}
                  style={{ left: pin.x * unit, top: pin.y * unit }}
                />
              ))}
            </div>
          ))}
      </div>
    </nav>
  );
}
