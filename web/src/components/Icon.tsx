const paths = {
  presets: 'M4 5h16M4 12h16M4 19h16M9 3v4M15 10v4M7 17v4',
  refresh:
    'M20 5v5h-5M4 19v-5h5M5.5 9a7.5 7.5 0 0 1 13-1.5L20 10M4 14l1.5 2.5a7.5 7.5 0 0 0 13-1.5',
  import: 'M12 3v12M7 10l5 5 5-5M4 20h16',
  export: 'M12 15V3M7 8l5-5 5 5M4 20h16',
  trash: 'M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13',
  file: 'M6 3h8l4 4v14H6zM14 3v4h4',
  check: 'M4 12.5l5 5L20 6.5',
  alert: 'M12 4v10M12 18.5v1.5',
  bolt: 'M13 3L5 14h6l-1 7 8-11h-6z',
} as const;

export function Icon({ name }: { name: keyof typeof paths }) {
  return (
    <svg
      className="icon"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}

export function BrandMark() {
  return (
    <svg className="brand-mark" viewBox="0 0 24 24" aria-hidden="true">
      <g fill="none" stroke="var(--color-cyan)" strokeWidth="2">
        <rect x="2" y="2" width="8" height="8" rx="1.5" />
        <rect x="2" y="14" width="8" height="8" rx="1.5" />
        <rect x="14" y="14" width="8" height="8" rx="1.5" />
      </g>
      <rect x="13" y="1" width="10" height="10" rx="2.5" fill="var(--color-purple)" />
    </svg>
  );
}

/** A device family at sidebar size, drawn to the same proportions as the rig. */
export function BlockGlyph({ blockType }: { blockType: string }) {
  const keys = blockType === 'lumi_keys' || blockType === 'seaboard';
  const control = ['live', 'loop', 'touch', 'developer'].includes(blockType);
  return (
    <svg className="block-glyph" viewBox="0 0 32 24" aria-hidden="true">
      {keys ? (
        <>
          <rect className="body" x="1" y="4" width="30" height="16" rx="2" />
          {[0, 1, 2, 3, 4].map(key => (
            <rect className="pixel" key={key} x={4 + key * 5} y="8" width="4" height="9" rx="0.8" />
          ))}
        </>
      ) : control ? (
        <>
          <rect className="body" x="4" y="6" width="24" height="12" rx="2" />
          {[0, 1, 2, 3].map(dot => (
            <rect
              className="pixel"
              key={dot}
              x={7.5 + dot * 4.6}
              y="10.4"
              width="3.2"
              height="3.2"
              rx="1.6"
            />
          ))}
        </>
      ) : (
        <>
          <rect className="body" x="6" y="2" width="20" height="20" rx="2" />
          {Array.from({ length: 9 }, (_, index) => (
            <rect
              className="pixel"
              key={index}
              x={9.5 + (index % 3) * 4.75}
              y={5.5 + Math.floor(index / 3) * 4.75}
              width="3.5"
              height="3.5"
              rx="0.7"
            />
          ))}
        </>
      )}
    </svg>
  );
}
