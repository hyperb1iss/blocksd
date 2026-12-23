import { useEffect, useId, useRef, useState } from 'react';
import type { SettingsList } from '../../hooks/useDeviceSettings';
import type { PresetLibrary as Library } from '../../hooks/usePresets';
import { blockTypeOf, deviceName, lowerFirst } from '../../lib/format';
import type { Device, Preset } from '../../lib/types';
import { BlockGlyph, Icon } from '../Icon';

const placeholders: Record<SettingsList, string> = {
  complete: 'preset name',
  reading: 'waiting for every setting',
  stalled: 'some settings are missing',
};

export function SavePreset({
  serial,
  disabled,
  list,
  library,
}: {
  serial: string;
  disabled: boolean;
  /** Until the block has sent every setting, a preset would miss some. */
  list: SettingsList;
  library: Library;
}) {
  const [name, setName] = useState('');
  return (
    <form
      className="save-preset"
      onSubmit={async event => {
        event.preventDefault();
        if (name.trim() && (await library.save(serial, name.trim()))) setName('');
      }}
    >
      <input
        aria-label="preset name"
        placeholder={placeholders[list]}
        value={name}
        maxLength={80}
        onChange={event => setName(event.target.value)}
        disabled={disabled || library.busy}
      />
      <button
        type="submit"
        className="button primary"
        disabled={disabled || library.busy || !name.trim()}
      >
        save current settings
      </button>
    </form>
  );
}

export function PresetLibrary({
  library,
  devices,
  connected,
  serial,
  children,
}: {
  library: Library;
  devices: Device[];
  connected: boolean;
  /** Limit the list to one block. */
  serial?: string;
  children?: React.ReactNode;
}) {
  const input = useRef<HTMLInputElement>(null);
  const presets = library.presets.filter(preset => !serial || preset.serial === serial);
  return (
    <section aria-label="saved presets">
      <div className="preset-bar">
        {serial ? children : <h1>presets</h1>}
        <button
          type="button"
          className="button"
          disabled={!connected || library.busy}
          onClick={() => input.current?.click()}
        >
          <Icon name="import" /> import
        </button>
        <input
          ref={input}
          type="file"
          accept=".json,application/json"
          hidden
          aria-label="import preset file"
          onChange={event => {
            const file = event.target.files?.[0];
            if (file) void library.importPreset(file);
            event.target.value = '';
          }}
        />
      </div>
      {library.error && (
        <p className="message error" role="alert">
          {lowerFirst(library.error)}
        </p>
      )}
      {library.notice && (
        <p className="message" role="status">
          {library.notice}
        </p>
      )}
      {presets.length ? (
        <ul className="presets">
          {presets.map(preset => (
            <PresetRow
              key={preset.id}
              preset={preset}
              library={library}
              device={devices.find(item => item.serial === preset.serial)}
              connected={connected}
              showDevice={!serial}
            />
          ))}
        </ul>
      ) : (
        <div className="empty">
          <h2>no presets yet</h2>
          <p>
            {serial
              ? 'name one above to save the settings this block has now.'
              : 'save one from a block, or import a preset file.'}
          </p>
        </div>
      )}
    </section>
  );
}

function PresetRow({
  preset,
  library,
  device,
  connected,
  showDevice,
}: {
  preset: Preset;
  library: Library;
  device?: Device;
  connected: boolean;
  showDevice: boolean;
}) {
  const noteId = useId();
  const [deleting, setDeleting] = useState(false);
  // The delete button and its question replace each other, so focus has to be carried across.
  const keep = useRef<HTMLButtonElement>(null);
  const trash = useRef<HTMLButtonElement>(null);
  const asked = useRef(false);
  useEffect(() => {
    if (deleting) keep.current?.focus();
    else if (asked.current) trash.current?.focus();
    asked.current = deleting;
  }, [deleting]);
  const application = library.applications[preset.id];
  const applying = library.presets.some(
    item => item.serial === preset.serial && library.applications[item.id]?.status === 'pending',
  );
  const online = connected && device?.ready === true;
  const locked = !connected || library.busy;
  const count = `${preset.values.length} setting${preset.values.length === 1 ? '' : 's'}`;
  return (
    <li className={online ? 'preset' : 'preset offline'}>
      {showDevice && <BlockGlyph blockType={blockTypeOf(preset.block_type)} />}
      <div className="preset-label">
        <h2>{preset.name}</h2>
        <p>
          {showDevice && <span>{device ? deviceName(device) : preset.block_type}</span>}
          {showDevice && !device && (
            <>
              <code>{preset.serial}</code>
              <span>not connected</span>
            </>
          )}
          {connected && device?.silent && <span>not answering</span>}
          {!application && <span>{count}</span>}
          {application && (
            <span className={`write-status ${application.status}`} role="status">
              {application.message}
            </span>
          )}
        </p>
      </div>
      {deleting ? (
        <div className="preset-actions">
          <span>delete this preset?</span>
          <button type="button" className="button" ref={keep} onClick={() => setDeleting(false)}>
            keep
          </button>
          <button
            type="button"
            className="button danger"
            disabled={library.busy}
            onClick={() => {
              setDeleting(false);
              void library.remove(preset);
            }}
          >
            delete
          </button>
        </div>
      ) : (
        <div className="preset-actions">
          <label
            className="restore"
            title="applies once each time the block connects over USB or the daemon starts"
          >
            <span id={noteId}>apply on connect</span>
            <button
              type="button"
              role="switch"
              className="switch"
              aria-checked={preset.auto_restore}
              aria-labelledby={noteId}
              disabled={locked}
              onClick={() => void library.updateDefault(preset)}
            />
          </label>
          <button
            className="button icon-only"
            type="button"
            disabled={locked}
            aria-label={`export ${preset.name}`}
            title="export"
            onClick={() => void library.exportPreset(preset)}
          >
            <Icon name="export" />
          </button>
          <button
            className="button icon-only"
            type="button"
            disabled={locked}
            aria-label={`delete ${preset.name}`}
            title="delete"
            ref={trash}
            onClick={() => setDeleting(true)}
          >
            <Icon name="trash" />
          </button>
          <button
            className="button primary"
            type="button"
            disabled={!online || library.busy || applying}
            onClick={() => void library.apply(preset)}
          >
            {application?.status === 'pending' ? 'applying' : 'apply'}
          </button>
        </div>
      )}
    </li>
  );
}
