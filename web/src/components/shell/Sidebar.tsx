import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { useBlocksd } from '../../hooks/useBlocksd';
import { deviceName } from '../../lib/format';
import type { PongResponse } from '../../lib/protocol';
import type { Device } from '../../lib/types';
import { Battery } from '../Battery';
import { BlockGlyph, BrandMark, Icon } from '../Icon';

export function Sidebar({
  devices,
  selected,
  presetsPage,
  presetCount,
}: {
  devices: Device[];
  selected?: string;
  presetsPage: boolean;
  presetCount: number;
}) {
  const names = devices.map(deviceName);
  return (
    <aside className="sidebar">
      <Link className="brand" to="/" aria-label="blocksd home">
        <BrandMark />
        <span>
          blocks<b>d</b>
        </span>
      </Link>
      <nav aria-label="main navigation">
        {devices.map((device, index) => {
          const current = !presetsPage && device.serial === selected;
          const name = names[index]!;
          return (
            <Link
              key={device.serial}
              to={`/device/${encodeURIComponent(device.serial)}`}
              className="nav-item"
              aria-current={current ? 'page' : undefined}
            >
              <BlockGlyph blockType={device.block_type} />
              <span className="nav-label">
                {name}
                <small>
                  {device.silent ? (
                    <span className="silent">not answering</span>
                  ) : (
                    <Battery device={device} />
                  )}
                  {names.indexOf(name) !== names.lastIndexOf(name) && (
                    <span className="nav-serial">{device.serial.slice(-4)}</span>
                  )}
                </small>
              </span>
            </Link>
          );
        })}
        <Link
          to="/presets"
          className="nav-item nav-presets"
          aria-current={presetsPage ? 'page' : undefined}
        >
          <Icon name="presets" />
          <span className="nav-label">presets</span>
          <span className="nav-count">{presetCount}</span>
        </Link>
      </nav>
      <ConnectionDetails />
    </aside>
  );
}

function ConnectionDetails() {
  const { connected, request } = useBlocksd();
  const [version, setVersion] = useState('');
  useEffect(() => {
    let active = true;
    if (connected)
      void request<PongResponse>({ type: 'ping' })
        .then(result => {
          if (active) setVersion(result.version);
        })
        .catch(() => {});
    return () => {
      active = false;
    };
  }, [connected, request]);
  return (
    <details className="connection">
      <summary>
        <span className={connected ? 'signal' : 'signal lost'} />
        <span role="status">{connected ? 'daemon connected' : 'reconnecting'}</span>
      </summary>
      <dl>
        <div>
          <dt>version</dt>
          <dd>{connected && version ? version : 'unavailable'}</dd>
        </div>
        <div>
          <dt>address</dt>
          <dd>{window.location.host}</dd>
        </div>
      </dl>
      <p>
        while blocksd is lighting a block, the drawing shows the colors on it. otherwise the moving
        light marks the block you selected. touches and buttons are live. musical MIDI goes straight
        to your DAW.
      </p>
    </details>
  );
}
