import { useState } from 'react';
import { useDeviceProgram } from '../../hooks/useDeviceProgram';
import { lowerFirst } from '../../lib/format';
import { programFilesError } from '../../lib/program';
import type { DeviceProgram } from '../../lib/types';
import { Icon } from '../Icon';

const stateLabels: Record<DeviceProgram['state'], string> = {
  idle: 'built in',
  compiling: 'compiling',
  uploading: 'uploading',
  waiting: 'waiting for the block',
  ready: 'running',
  uploaded: 'uploaded',
  unresponsive: 'not answering',
};

function describe(connected: boolean, program: DeviceProgram | null): string {
  if (!connected) return 'reconnect to read the current program.';
  if (!program) return 'reading the current program.';
  if (program.state === 'uploaded' && program.owner === 'custom')
    return 'the block has the whole program. blocksd cannot tell whether it is running.';
  if (program.state === 'unresponsive')
    return program.owner === 'custom'
      ? 'the block has not acknowledged the complete upload. check its connection.'
      : 'the lighting program has not answered. check the connection.';
  return lowerFirst(program.message);
}

export function ProgramPanel({ serial }: { serial: string }) {
  const { program, statusError, loadError, busy, load, restore, connected } =
    useDeviceProgram(serial);
  const [file, setFile] = useState<File | null>(null);
  const [includes, setIncludes] = useState<File[]>([]);
  const fileError = programFilesError(file, includes);
  const loading = busy !== null || program?.state === 'compiling' || program?.state === 'uploading';
  const disabled = !connected || loading;
  const replaced = program !== null && program.owner !== 'device';
  const state = busy ?? program?.state;
  const problem = fileError || loadError;
  return (
    <div className="program">
      <section aria-label="current program">
        <div className="program-title">
          <h2>{program?.name ?? 'device program'}</h2>
          {state && connected && (
            <span className={`state ${state}`} role="status">
              {busy ?? (program && stateLabels[program.state])}
            </span>
          )}
        </div>
        {statusError ? (
          <p className="message error" role="alert">
            {lowerFirst(statusError)}
          </p>
        ) : (
          <p aria-live="polite">{describe(connected, program)}</p>
        )}
        {replaced && (
          <>
            <dl>
              <div>
                <dt>code</dt>
                <dd>{program.code_size} bytes</dd>
              </div>
              <div>
                <dt>memory</dt>
                <dd>{program.heap_size} bytes</dd>
              </div>
            </dl>
            <button
              type="button"
              className="button"
              disabled={!connected || busy !== null || program.state === 'compiling'}
              onClick={() => void restore()}
            >
              {busy === 'restoring' ? 'restoring' : 'restore saved program'}
            </button>
            <p>restoring goes back to the program saved on the block. settings stay as they are.</p>
          </>
        )}
      </section>
      <form
        aria-label="load a program"
        onSubmit={event => {
          event.preventDefault();
          if (file && !disabled && !fileError) void load(file, includes);
        }}
      >
        <h2>load a LittleFoot program</h2>
        <FileField
          label="program"
          prompt="choose a .littlefoot file"
          accept=".littlefoot"
          files={file ? [file] : []}
          disabled={disabled}
          onChange={files => setFile(files[0] ?? null)}
        />
        <FileField
          label="include files, if it needs its own"
          prompt="the standard library is built in"
          multiple
          files={includes}
          disabled={disabled}
          onChange={setIncludes}
        />
        {problem && (
          <pre className="message error" role="alert">
            {lowerFirst(problem)}
          </pre>
        )}
        <button
          type="submit"
          className="button primary"
          disabled={disabled || !file || Boolean(fileError)}
        >
          {busy === 'compiling' ? 'compiling' : 'load program'}
        </button>
        <p>it replaces the running program and is not saved as the startup default.</p>
      </form>
    </div>
  );
}

function FileField({
  label,
  prompt,
  files,
  onChange,
  ...input
}: {
  label: string;
  prompt: string;
  files: File[];
  onChange: (files: File[]) => void;
  accept?: string;
  multiple?: boolean;
  disabled: boolean;
}) {
  return (
    <label className="file-field">
      <span>{label}</span>
      <input
        {...input}
        type="file"
        onChange={event => onChange(Array.from(event.target.files ?? []))}
      />
      <span className={files.length ? 'file-name chosen' : 'file-name'}>
        <Icon name="file" />
        {files.length ? files.map(file => file.name).join(', ') : prompt}
      </span>
    </label>
  );
}
