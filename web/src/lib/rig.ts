import type { Device, DeviceConnection } from './types';

/** Block edges in clockwise order, matching the SDK's rotation arithmetic. */
type Edge = 0 | 1 | 2 | 3;
const N = 0;
const E = 1;
const S = 2;
const W = 3;

interface Port {
  edge: Edge;
  /** Units from the edge's first corner, walking clockwise around the block. */
  offset: number;
}
interface Shape {
  width: number;
  height: number;
  ports: Port[];
}
const shape = (width: number, height: number, ports: [Edge, number][]): Shape => ({
  width,
  height,
  ports: ports.map(([edge, offset]) => ({ edge, offset })),
});

// Sizes and port order come from BlockDataSheet in the ROLI SDK's
// roli_BlockModels.h; offsets come from getUnitForIndex in roli_Detector.cpp.
const PAD = shape(2, 2, [
  [N, 0],
  [N, 1],
  [E, 0],
  [E, 1],
  [S, 0],
  [S, 1],
  [W, 0],
  [W, 1],
]);
const CONTROL = shape(2, 1, [
  [N, 0],
  [N, 1],
  [E, 0],
  [S, 0],
  [S, 1],
  [W, 0],
]);
const SEABOARD = shape(6, 3, [
  [W, 1],
  [N, 1],
  [N, 4],
  [E, 1],
]);
const LUMI = shape(6, 3, [
  [W, 1],
  [W, 2],
  [N, 0],
  [N, 2],
  [N, 3],
  [N, 5],
  [E, 0],
  [E, 1],
]);
const SHAPES: Record<string, Shape> = {
  lightpad: PAD,
  lightpad_m: PAD,
  seaboard: SEABOARD,
  lumi_keys: LUMI,
  live: CONTROL,
  loop: CONTROL,
  developer: CONTROL,
  touch: CONTROL,
};
export const shapeOf = (blockType: string): Shape => SHAPES[blockType] ?? PAD;

export interface Placement {
  device: Device;
  /** Top left of the rotated bounds, in block units. */
  x: number;
  y: number;
  width: number;
  height: number;
  /** Clockwise quarter turns. */
  rotation: number;
}
/** A connected DNA port, centered on the seam between two blocks. */
export interface Pin {
  x: number;
  y: number;
  vertical: boolean;
}
export interface Rig {
  width: number;
  height: number;
  placements: Placement[];
  pins: Pin[];
}

function bounds(device: Device, rotation: number) {
  const { width, height } = shapeOf(device.block_type);
  return rotation % 2 ? { width: height, height: width } : { width, height };
}

/** Where the neighbor's top left lands relative to this block's top left. */
function offsetTo(
  side: number,
  mine: { width: number; height: number },
  myOffset: number,
  theirs: { width: number; height: number },
  theirOffset: number,
): [number, number] {
  if (side === N) return [myOffset - (theirs.width - theirOffset - 1), -theirs.height];
  if (side === E) return [mine.width, myOffset - (theirs.height - theirOffset - 1)];
  if (side === S) return [mine.width - myOffset - 1 - theirOffset, mine.height];
  return [-theirs.width, mine.height - myOffset - 1 - theirOffset];
}

function pinAt(place: Placement, port: Port): Pin {
  const side = (place.rotation + port.edge) % 4;
  const along = port.offset + 0.5;
  if (side === N) return { x: place.x + along, y: place.y, vertical: true };
  if (side === E) return { x: place.x + place.width, y: place.y + along, vertical: false };
  if (side === S)
    return { x: place.x + place.width - along, y: place.y + place.height, vertical: true };
  return { x: place.x, y: place.y + place.height - along, vertical: false };
}

/**
 * Arrange each group of joined blocks the way it sits on the desk.
 *
 * The largest block in a group keeps its natural orientation, so keyboards read
 * the right way up. Links with a port the block does not have are ignored.
 */
export function layoutRigs(devices: Device[], connections: DeviceConnection[]): Rig[] {
  const links = connections.flatMap(link => {
    const a = devices.find(device => device.uid === link.device1_uid);
    const b = devices.find(device => device.uid === link.device2_uid);
    const portA = a && shapeOf(a.block_type).ports[link.port1];
    const portB = b && shapeOf(b.block_type).ports[link.port2];
    if (!a || !b || a === b || !portA || !portB) return [];
    return [
      { from: a, fromPort: portA, to: b, toPort: portB },
      { from: b, fromPort: portB, to: a, toPort: portA },
    ];
  });
  const area = (device: Device) => {
    const { width, height } = shapeOf(device.block_type);
    return width * height;
  };
  const placed = new Set<number>();
  const rigs: { first: number; rig: Rig }[] = [];
  for (const root of [...devices].sort((a, b) => area(b) - area(a))) {
    if (placed.has(root.uid)) continue;
    placed.add(root.uid);
    const placements: Placement[] = [{ device: root, x: 0, y: 0, rotation: 0, ...bounds(root, 0) }];
    for (let index = 0; index < placements.length; index++) {
      const mine = placements[index]!;
      for (const link of links) {
        if (link.from !== mine.device || placed.has(link.to.uid)) continue;
        placed.add(link.to.uid);
        const rotation = (6 + mine.rotation + link.fromPort.edge - link.toPort.edge) % 4;
        const theirs = bounds(link.to, rotation);
        const side = (mine.rotation + link.fromPort.edge) % 4;
        const [dx, dy] = offsetTo(side, mine, link.fromPort.offset, theirs, link.toPort.offset);
        placements.push({
          device: link.to,
          x: mine.x + dx,
          y: mine.y + dy,
          rotation,
          ...theirs,
        });
      }
    }
    const left = Math.min(...placements.map(place => place.x));
    const top = Math.min(...placements.map(place => place.y));
    for (const place of placements) {
      place.x -= left;
      place.y -= top;
    }
    const order = devices.map(device => device.uid);
    rigs.push({
      first: Math.min(...placements.map(place => order.indexOf(place.device.uid))),
      rig: {
        width: Math.max(...placements.map(place => place.x + place.width)),
        height: Math.max(...placements.map(place => place.y + place.height)),
        placements,
        pins: links
          .filter((_, index) => index % 2 === 0)
          .flatMap(link => {
            const place = placements.find(item => item.device === link.from);
            return place ? [pinAt(place, link.fromPort)] : [];
          }),
      },
    });
  }
  return rigs.sort((a, b) => a.first - b.first).map(({ rig }) => rig);
}
