import { blockTypeLabels } from './constants';

export const deviceName = (device: { name: string; block_type: string }): string =>
  device.name || blockTypeLabels[device.block_type] || 'ROLI Block';

/** The API block type behind a preset's stored family name. */
export const blockTypeOf = (family: string): string =>
  Object.keys(blockTypeLabels).find(type => blockTypeLabels[type] === family) ?? 'unknown';

/**
 * Daemon text starts sentences with a capital; the dashboard does not.
 * Acronyms and names such as MIDI, X and LittleFoot keep their casing.
 */
export const lowerFirst = (text: string): string =>
  /^[A-Z][a-z]+\b/.test(text) ? text.charAt(0).toLowerCase() + text.slice(1) : text;
