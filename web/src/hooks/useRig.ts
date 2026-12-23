import { useEffect, useMemo, useRef, useState } from 'react';
import type { Device, DeviceConnection } from '../lib/types';
import { useBlocksd } from './useBlocksd';

interface RigState {
  devices: Device[];
  connections: DeviceConnection[];
}
const EMPTY: RigState = { devices: [], connections: [] };
/** Every block is unready until its first answer, which takes well under a second. */
const CONNECTING_MS = 2000;

/**
 * Connected devices and the DNA links between them.
 *
 * A `topology_changed` event describes one USB group, so every change asks for
 * the topology across all groups instead of applying the event directly.
 */
export function useRig(): RigState {
  const { send, subscribe, connected } = useBlocksd();
  const [rig, setRig] = useState<RigState>(EMPTY);
  useEffect(
    () =>
      subscribe(msg => {
        if (msg.type === 'topology_response')
          setRig({ devices: msg.devices, connections: msg.connections });
        else if (
          msg.type === 'topology_changed' ||
          msg.type === 'device_added' ||
          msg.type === 'device_removed'
        )
          send({ type: 'topology' });
      }),
    [subscribe, send],
  );
  useEffect(() => {
    if (!connected) {
      setRig(EMPTY);
      return;
    }
    send({ type: 'topology' });
    const timer = setInterval(() => send({ type: 'topology' }), 5000);
    return () => clearInterval(timer);
  }, [connected, send]);
  const silent = useSilent(rig.devices);
  return useMemo(
    () => ({
      ...rig,
      devices: rig.devices.map(device =>
        !device.ready && silent.has(device.serial) ? { ...device, silent: true } : device,
      ),
    }),
    [rig, silent],
  );
}

/** Serials of the blocks that have been unready for longer than connecting takes. */
function useSilent(devices: Device[]): ReadonlySet<string> {
  const [silent, setSilent] = useState<ReadonlySet<string>>(new Set());
  // Kept per block, so one that comes and goes does not hold back the others.
  const since = useRef(new Map<string, number>());
  const unready = devices
    .filter(device => !device.ready)
    .map(device => device.serial)
    .join(' ');
  useEffect(() => {
    const now = performance.now();
    const started = new Map<string, number>();
    for (const serial of unready.split(' ').filter(Boolean))
      started.set(serial, since.current.get(serial) ?? now);
    since.current = started;
    const overdue = [...started].filter(([, start]) => now - start >= CONNECTING_MS);
    setSilent(new Set(overdue.map(([serial]) => serial)));
    const timers = [...started].map(([serial, start]) =>
      setTimeout(
        () => setSilent(known => new Set(known).add(serial)),
        Math.max(0, start + CONNECTING_MS - now),
      ),
    );
    return () => timers.forEach(clearTimeout);
  }, [unready]);
  return silent;
}
