import { useEffect, useState } from 'react';
import type { Device, DeviceConnection } from '../lib/types';
import { useBlocksd } from './useBlocksd';

interface RigState {
  devices: Device[];
  connections: DeviceConnection[];
}
const EMPTY: RigState = { devices: [], connections: [] };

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
  return rig;
}
