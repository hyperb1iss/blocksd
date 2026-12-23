import { useLocation, useParams } from 'react-router';
import { useBlocksd } from '../hooks/useBlocksd';
import { usePresets } from '../hooks/usePresets';
import { useRig } from '../hooks/useRig';
import { deviceName } from '../lib/format';
import { DeviceWorkspace } from './device/DeviceWorkspace';
import { PresetLibrary } from './presets/PresetLibrary';
import { RigStage } from './rig/RigStage';
import { SearchingStage } from './rig/SearchingStage';
import { Sidebar } from './shell/Sidebar';

export function Studio() {
  const { connected } = useBlocksd();
  const { devices, connections } = useRig();
  const library = usePresets();
  const { serial, view } = useParams();
  const presetsPage = useLocation().pathname === '/presets';
  const device = serial ? devices.find(item => item.serial === serial) : devices[0];
  const title = presetsPage ? 'presets' : device && deviceName(device);
  return (
    <div className="studio">
      <title>{title ? `${title} · blocksd` : 'blocksd'}</title>
      <a href="#workspace" className="skip-link">
        skip to workspace
      </a>
      <Sidebar
        devices={devices}
        selected={device?.serial}
        presetsPage={presetsPage}
        presetCount={library.presets.length}
      />
      <main id="workspace" className="workspace">
        {presetsPage ? (
          <div className="page">
            <PresetLibrary library={library} devices={devices} connected={connected} />
          </div>
        ) : (
          <>
            {devices.length > 0 && (
              <RigStage devices={devices} connections={connections} selected={device?.serial} />
            )}
            {device ? (
              <DeviceWorkspace
                key={device.serial}
                device={device}
                devices={devices}
                library={library}
                view={view}
              />
            ) : (
              <SearchingStage connected={connected} missing={devices.length > 0} />
            )}
          </>
        )}
      </main>
    </div>
  );
}
