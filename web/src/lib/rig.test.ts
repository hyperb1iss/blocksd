import assert from 'node:assert/strict';
import { test } from 'node:test';
import { layoutRigs } from './rig.ts';
import type { Device, DeviceConnection } from './types.ts';

let uid = 0;
const block = (block_type: string): Device => ({
  uid: ++uid,
  serial: `SERIAL${uid}`,
  block_type,
  name: block_type,
  battery_level: 100,
  battery_charging: false,
  grid_width: 0,
  grid_height: 0,
  firmware_version: null,
  ready: true,
});
const link = (a: Device, port1: number, b: Device, port2: number): DeviceConnection => ({
  device1_uid: a.uid,
  device2_uid: b.uid,
  port1,
  port2,
});
const places = (devices: Device[], links: DeviceConnection[]) =>
  layoutRigs(devices, links).map(rig =>
    rig.placements.map(({ device, x, y, rotation }) => [device.block_type, x, y, rotation]),
  );

test('a LUMI joined to a Lightpad by two ports sits flush on its right', () => {
  // The links reported by a real Lightpad M and LUMI Keys pair.
  const lumi = block('lumi_keys');
  const pad = block('lightpad_m');
  const [rig] = layoutRigs([lumi, pad], [link(pad, 3, lumi, 0), link(pad, 2, lumi, 1)]);
  assert.deepEqual(places([lumi, pad], [link(pad, 3, lumi, 0), link(pad, 2, lumi, 1)]), [
    [
      ['lumi_keys', 2, 0, 0],
      ['lightpad_m', 0, 0, 0],
    ],
  ]);
  assert.deepEqual([rig?.width, rig?.height], [8, 3]);
  assert.deepEqual(rig?.pins, [
    { x: 2, y: 1.5, vertical: false },
    { x: 2, y: 0.5, vertical: false },
  ]);
});

test('a block joined by a different edge is turned to meet it', () => {
  // The Live Block's west edge meets the Lightpad's north edge, so it stands upright.
  const pad = block('lightpad');
  const live = block('live');
  const [rig] = layoutRigs([pad, live], [link(pad, 0, live, 5)]);
  const placed = rig?.placements.find(place => place.device === live);
  assert.deepEqual([placed?.x, placed?.y, placed?.width, placed?.height], [0, 0, 1, 2]);
  assert.equal(placed?.rotation, 3);
});

test('both ends of every link agree on where the seam is', () => {
  const seaboard = block('seaboard');
  const pad = block('lightpad');
  const loop = block('loop');
  const devices = [seaboard, pad, loop];
  const forward = [link(seaboard, 2, pad, 4), link(pad, 1, loop, 2)];
  const reverse = forward.map(item => ({
    device1_uid: item.device2_uid,
    device2_uid: item.device1_uid,
    port1: item.port2,
    port2: item.port1,
  }));
  assert.deepEqual(
    layoutRigs(devices, forward).map(rig => rig.pins),
    layoutRigs(devices, reverse).map(rig => rig.pins),
  );
});

test('unlinked blocks stand apart in the order the daemon lists them', () => {
  const pad = block('lightpad');
  const lumi = block('lumi_keys');
  assert.deepEqual(places([pad, lumi], []), [[['lightpad', 0, 0, 0]], [['lumi_keys', 0, 0, 0]]]);
});

test('a link to a missing block or an unknown port is ignored', () => {
  const pad = block('lightpad');
  const lumi = block('lumi_keys');
  const gone = block('live');
  const links = [link(pad, 3, gone, 5), link(pad, 63, lumi, 0)];
  assert.equal(layoutRigs([pad, lumi], links).length, 2);
});
