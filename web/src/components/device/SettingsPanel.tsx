import { useBlocksd } from '../../hooks/useBlocksd';
import type { useDeviceSettings } from '../../hooks/useDeviceSettings';
import { lowerFirst } from '../../lib/format';
import type { ConfigValue } from '../../lib/types';
import { SettingControl } from './SettingControl';

export function SettingsPanel({
  settings,
  locked,
}: {
  settings: ReturnType<typeof useDeviceSettings>;
  /** A preset is being applied, so single edits wait. */
  locked: boolean;
}) {
  const { connected } = useBlocksd();
  const metadata = new Map(settings.schema.map(item => [item.item, item]));
  const groups = new Map<string, ConfigValue[]>();
  for (const value of settings.values) {
    const group = lowerFirst(metadata.get(value.item)?.group ?? 'other');
    groups.set(group, [...(groups.get(group) ?? []), value]);
  }
  return (
    <>
      {settings.error && (
        <p role="alert" className="message error">
          {lowerFirst(settings.error)}
        </p>
      )}
      {settings.values.length ? (
        <div className="setting-groups">
          {[...groups].map(([group, values]) => (
            <section key={group} aria-label={`${group} settings`}>
              <h2>{group}</h2>
              {values.map(value => (
                <SettingControl
                  key={value.item}
                  value={value}
                  metadata={metadata.get(value.item)}
                  write={settings.writes[value.item]}
                  disabled={!connected || locked}
                  onChange={(item, next) => void settings.setValue(item, next)}
                />
              ))}
            </section>
          ))}
        </div>
      ) : settings.loading ? (
        <div className="empty" role="status">
          <span className="loading" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          <p>reading settings from your block</p>
        </div>
      ) : (
        <div className="empty">
          <h2>no settings reported</h2>
          <p>the program running on this block has not offered any.</p>
          <button
            type="button"
            className="button"
            disabled={!connected}
            onClick={() => void settings.refresh()}
          >
            read again
          </button>
        </div>
      )}
    </>
  );
}
