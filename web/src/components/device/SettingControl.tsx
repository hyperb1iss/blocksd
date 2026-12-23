import { useEffect, useId, useRef, useState } from 'react';
import type { WriteState } from '../../hooks/useDeviceSettings';
import { lowerFirst } from '../../lib/format';
import type { ConfigMetadata, ConfigValue } from '../../lib/types';
import { Icon } from '../Icon';

/** Wider ranges, such as packed colors, are typed instead of dragged. */
const MAX_SLIDER_RANGE = 512;
const MAX_SEGMENT_CHARACTERS = 20;
const SHARPS = [1, 3, 6, 8, 10];
const SLIDER_KEYS = /^(Arrow|Page|Home|End)/;

interface Props {
  value: ConfigValue;
  metadata?: ConfigMetadata;
  write?: WriteState;
  onChange: (item: number, value: number) => void;
  disabled: boolean;
}

export function SettingControl({ value, metadata, write, onChange, disabled }: Props) {
  const id = useId();
  const label = lowerFirst(metadata?.label ?? `setting ${value.item}`);
  const readonly = value.writable === false || value.min === value.max;
  const shown = write?.status === 'pending' ? write.value : value.value;
  const options = metadata?.kind === 'options' ? (metadata.options ?? []) : [];
  const toggle =
    metadata?.kind === 'toggle' &&
    (value.value === 0 || value.value === 1) &&
    value.min <= 0 &&
    value.max >= 1;
  const change = (next: number) => {
    if (next !== shown) onChange(value.item, next);
  };
  const shared = { id, label, value: shown, disabled, onChange: change };
  return (
    <div className={`setting ${write?.status ?? ''}`}>
      <div className="setting-label">
        <span id={`${id}-label`}>{label}</span>
        {metadata?.description && <small>{lowerFirst(metadata.description)}</small>}
        <WriteStatus write={write} />
      </div>
      {readonly ? (
        <output aria-labelledby={`${id}-label`} title="reported by the block, read only">
          {value.value}
        </output>
      ) : toggle ? (
        <button
          type="button"
          role="switch"
          aria-checked={shown === 1}
          aria-labelledby={`${id}-label`}
          className="switch"
          disabled={disabled}
          onClick={() => change(shown === 1 ? 0 : 1)}
        />
      ) : options.length ? (
        <Choice {...shared} options={options} notes={metadata?.key === 'key'} />
      ) : (
        <Amount {...shared} min={value.min} max={value.max} />
      )}
    </div>
  );
}

function WriteStatus({ write }: { write?: WriteState }) {
  return (
    <span className="write-status" aria-live="polite">
      {write?.status === 'pending' && 'waiting for the block'}
      {write?.status === 'confirmed' && (
        <>
          <Icon name="check" /> confirmed
        </>
      )}
      {write?.status === 'error' && lowerFirst(write.message ?? 'could not change this setting.')}
    </span>
  );
}

interface ControlProps {
  id: string;
  label: string;
  value: number;
  disabled: boolean;
  onChange: (value: number) => void;
}

function Choice({
  id,
  label,
  value,
  disabled,
  onChange,
  options,
  notes,
}: ControlProps & { options: { value: number; label: string }[]; notes: boolean }) {
  const known = options.some(option => option.value === value);
  const keyboard = notes && options.length === 12;
  const characters = options.reduce((total, option) => total + option.label.length, 0);
  if (!known || (!keyboard && characters > MAX_SEGMENT_CHARACTERS))
    return (
      <select
        aria-labelledby={`${id}-label`}
        value={value}
        disabled={disabled}
        onChange={event => onChange(Number(event.target.value))}
      >
        {!known && <option value={value}>block value {value}</option>}
        {options.map(option => (
          <option key={option.value} value={option.value}>
            {lowerFirst(option.label)}
          </option>
        ))}
      </select>
    );
  return (
    <fieldset className={keyboard ? 'octave' : 'segments'} aria-label={label} disabled={disabled}>
      {options.map(option => (
        <label
          key={option.value}
          className={keyboard && SHARPS.includes(option.value) ? 'sharp' : undefined}
        >
          <input
            type="radio"
            name={id}
            checked={option.value === value}
            onChange={() => onChange(option.value)}
          />
          <span>{lowerFirst(option.label)}</span>
        </label>
      ))}
    </fieldset>
  );
}

function Amount({
  id,
  label,
  value,
  disabled,
  onChange,
  min,
  max,
}: ControlProps & { min: number; max: number }) {
  // Each is set only while its own input is being edited. Otherwise the block's value shows.
  const [dragged, setDragged] = useState<number | null>(null);
  const [typed, setTyped] = useState<string | null>(null);
  const slider = useRef<HTMLInputElement>(null);
  const keyHeld = useRef(false);
  const text = typed ?? String(dragged ?? value);
  const number = Number(text);
  const valid = /^-?\d+$/.test(text.trim()) && number >= min && number <= max;
  const settle = () => {
    keyHeld.current = false;
    if (dragged === null) return;
    setDragged(null);
    onChange(dragged);
  };
  const enter = () => {
    if (typed === null || !valid) return;
    setTyped(null);
    onChange(number);
  };
  const latest = useRef(settle);
  latest.current = settle;
  const sliding = max - min <= MAX_SLIDER_RANGE;
  // Assistive technology can move a slider without a pointer or a key. The DOM change event
  // covers that; a held arrow key fires it on every repeat, so key presses settle on release.
  useEffect(() => {
    const element = slider.current;
    if (!element || !sliding) return;
    const changed = () => {
      if (!keyHeld.current) latest.current();
    };
    element.addEventListener('change', changed);
    return () => element.removeEventListener('change', changed);
  }, [sliding]);
  const position = (point: number) => `${((point - min) / (max - min)) * 100}%`;
  const at = typed !== null && valid ? number : (dragged ?? value);
  const origin = Math.max(min, Math.min(max, 0));
  return (
    <div className="amount">
      {sliding && (
        <input
          ref={slider}
          type="range"
          aria-labelledby={`${id}-label`}
          min={min}
          max={max}
          step={1}
          value={at}
          disabled={disabled}
          onChange={event => setDragged(Number(event.target.value))}
          onKeyDown={event => {
            if (SLIDER_KEYS.test(event.key)) keyHeld.current = true;
          }}
          onKeyUp={event => {
            if (SLIDER_KEYS.test(event.key)) settle();
          }}
          onPointerUp={settle}
          // The browser cancels a touch that turns into a scroll, so nothing was chosen.
          onPointerCancel={() => setDragged(null)}
          onBlur={settle}
          style={
            {
              '--from': position(Math.min(origin, at)),
              '--to': position(Math.max(origin, at)),
            } as React.CSSProperties
          }
        />
      )}
      <input
        type="text"
        inputMode="numeric"
        aria-label={`${label}, exact value`}
        aria-invalid={!valid}
        aria-describedby={`${id}-range`}
        value={text}
        disabled={disabled}
        onChange={event => setTyped(event.target.value)}
        onFocus={event => event.target.select()}
        onKeyDown={event => {
          if (event.key === 'Enter') enter();
          if (event.key === 'Escape') setTyped(null);
        }}
        onBlur={() => {
          enter();
          setTyped(null);
        }}
      />
      <small id={`${id}-range`} hidden={valid}>
        {min} to {max}
      </small>
    </div>
  );
}
