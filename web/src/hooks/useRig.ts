import { useEffect, useMemo, useState } from 'react';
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
  const unready = devices
    .filter(device => !device.ready)
    .map(device => device.serial)
    .join(' ');
  useEffect(() => {
    const serials = new Set(unready.split(' '));
    setSilent(known => new Set([...known].filter(serial => serials.has(serial))));
    const timer = setTimeout(() => setSilent(serials), CONNECTING_MS);
    return () => clearTimeout(timer);
  }, [unready]);
  return silent;
}
