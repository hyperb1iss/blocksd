import type {
  ConfigMetadata,
  ConfigValue,
  Device,
  DeviceConnection,
  DeviceProgram,
  TouchData,
} from './types';

// ── Requests ────────────────────────────────────────────────────────────

export type Request =
  | { type: 'ping'; id?: string }
  | { type: 'discover'; id?: string }
  | { type: 'topology'; id?: string }
  | ({ type: 'config_get'; refresh?: boolean; id?: string } & (
      | { uid: number }
      | { serial: string }
    ))
  | { type: 'config_set'; uid: number; item: number; value: number; id?: string }
  | { type: 'frame'; uid: number; pixels: string; id?: string }
  | { type: 'led_get'; serial: string; id?: string }
  | { type: 'brightness'; uid: number; value: number }
  | { type: 'program_status'; serial: string; id?: string }
  | { type: 'program_reset'; serial: string; id?: string }
  | {
      type: 'program_load';
      serial: string;
      name: string;
      source: string;
      includes?: Record<string, string>;
      id?: string;
    }
  | { type: 'subscribe'; events: string[] };

// ── Responses & Events ──────────────────────────────────────────────────

export interface PongResponse {
  type: 'pong';
  version: string;
  uptime_seconds: number;
  device_count: number;
  id?: string;
}

export interface DiscoverResponse {
  type: 'discover_response';
  devices: Device[];
  id?: string;
}

export interface TopologyResponse {
  type: 'topology_response';
  devices: Device[];
  connections: DeviceConnection[];
  id?: string;
}

export interface ConfigValuesResponse {
  type: 'config_values';
  uid: number;
  serial?: string;
  schema?: ConfigMetadata[];
  values: ConfigValue[];
  /** Whether the block has reported its whole list. */
  complete: boolean;
  id?: string;
}

export interface ConfigAckResponse {
  type: 'config_ack';
  uid: number;
  serial?: string;
  status?: 'pending' | 'error';
  message?: string;
  item: number;
  ok: boolean;
  id?: string;
}

export interface LedColorsResponse {
  type: 'led_colors';
  uid: number;
  /** Base64 RGB888 pixels, or null while blocksd is not lighting the block. */
  pixels: string | null;
  id?: string;
}

export interface ProgramStatusResponse {
  type: 'program_status';
  uid: number;
  serial?: string;
  program: DeviceProgram;
  id?: string;
}

export interface DeviceAddedEvent {
  type: 'device_added';
  device: Device;
}

export interface DeviceRemovedEvent {
  type: 'device_removed';
  uid: number;
}

export interface TopologyChangedEvent {
  type: 'topology_changed';
  devices: Device[];
  connections: DeviceConnection[];
}

export interface ConfigChangedEvent {
  type: 'config_changed';
  schema?: ConfigMetadata;
  uid: number;
  serial?: string;
  min?: number;
  max?: number;
  writable?: boolean;
  item: number;
  value: number;
}

export interface ConfigResetEvent {
  type: 'config_reset';
  uid: number;
  serial?: string;
}

export interface ConfigCompleteEvent {
  type: 'config_complete';
  uid: number;
  serial?: string;
}

export interface TouchEvent {
  type: 'touch';
  uid: number;
  action: TouchData['action'];
  index: number;
  /** Device clock in milliseconds. */
  timestamp: number;
  x: number;
  y: number;
  z: number;
  vx: number;
  vy: number;
  vz: number;
}

export interface ButtonEvent {
  type: 'button';
  uid: number;
  action: 'press' | 'release';
  button_id: number;
  button: string | null;
  timestamp: number;
}

export type ServerMessage =
  | PongResponse
  | DiscoverResponse
  | TopologyResponse
  | ConfigValuesResponse
  | ConfigAckResponse
  | ProgramStatusResponse
  | LedColorsResponse
  | DeviceAddedEvent
  | DeviceRemovedEvent
  | TopologyChangedEvent
  | ConfigChangedEvent
  | ConfigResetEvent
  | ConfigCompleteEvent
  | TouchEvent
  | ButtonEvent
  | { type: 'subscribed'; events: string[] }
  | { type: 'error'; message: string; id?: string };
