import { Link } from 'react-router';
import { useBlocksd } from '../../hooks/useBlocksd';
import { useDeviceSettings } from '../../hooks/useDeviceSettings';
import type { PresetLibrary as Library } from '../../hooks/usePresets';
import { deviceName } from '../../lib/format';
import type { Device } from '../../lib/types';
import { Icon } from '../Icon';
import { PresetLibrary, SavePreset } from '../presets/PresetLibrary';
import { ProgramPanel } from './ProgramPanel';
import { SettingsPanel } from './SettingsPanel';

export function DeviceWorkspace({
  device,
  devices,
  library,
  view = 'settings',
}: {
  device: Device;
  devices: Device[];
  library: Library;
  view?: string;
}) {
  const { connected } = useBlocksd();
  const settings = useDeviceSettings(device);
  const base = `/device/${encodeURIComponent(device.serial)}`;
  const presets = library.presets.filter(preset => preset.serial === device.serial);
  const presetPending = presets.some(
    preset => library.applications[preset.id]?.status === 'pending',
  );
  const pending =
    presetPending || Object.values(settings.writes).some(write => write.status === 'pending');
  const answering = connected && device.ready;
  const silent = !connected || device.silent === true;
  const reading = answering && settings.list === 'reading';
  const active = view === 'presets' || view === 'program' ? view : 'settings';
  const tab = (id: string, to: string, label: string, count?: number) => (
    <Link to={to} aria-current={active === id ? 'page' : undefined} preventScrollReset>
      {label}
      {count !== undefined && <span>{count}</span>}
    </Link>
  );
  return (
    <div className="page">
      <header className="device-header">
        <h1>{deviceName(device)}</h1>
        <dl>
          <div>
            <dt>firmware</dt>
            <dd>{device.firmware_version || 'not reported'}</dd>
          </div>
          <div>
            <dt>serial</dt>
            <dd>{device.serial}</dd>
          </div>
        </dl>
      </header>
      {connected && device.silent && (
        <div className="message warning" role="status">
          <strong>not answering</strong>
          <p>
            blocksd can see this block but gets no reply, so nothing sent to it will work. if this
            lasts, turn the block off and on.
          </p>
        </div>
      )}
      <div className="tabs">
        <nav aria-label={`${deviceName(device)} sections`}>
          {tab('settings', base, 'settings')}
          {tab('presets', `${base}/presets`, 'presets', presets.length)}
          {tab('program', `${base}/program`, 'program')}
        </nav>
        {(active === 'settings' || (active === 'presets' && settings.list === 'stalled')) && (
          <button
            className="button quiet"
            type="button"
            disabled={!answering || settings.loading || reading || pending}
            onClick={() => void settings.refresh()}
            aria-label={reading ? 'reading device settings' : 'refresh device settings'}
          >
            <Icon name="refresh" /> {reading ? 'reading' : 'refresh'}
          </button>
        )}
      </div>
      {active === 'settings' && (
        <SettingsPanel
          settings={settings}
          answering={answering}
          silent={silent}
          locked={presetPending}
        />
      )}
      {active === 'presets' && (
        <PresetLibrary
          library={library}
          devices={devices}
          connected={connected}
          serial={device.serial}
        >
          <SavePreset
            serial={device.serial}
            library={library}
            list={settings.list}
            disabled={
              !answering || !settings.values.length || pending || settings.list !== 'complete'
            }
          />
        </PresetLibrary>
      )}
      {/* Stays mounted so a compile keeps its result while another tab is open. */}
      <div hidden={active !== 'program'}>
        <ProgramPanel serial={device.serial} answering={answering} silent={silent} />
      </div>
    </div>
  );
}
