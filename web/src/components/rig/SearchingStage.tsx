import { Link } from 'react-router';

const GRID = 15;

/** Shown while there is no block to work with: the daemon is away, or nothing is plugged in. */
export function SearchingStage({ connected, missing }: { connected: boolean; missing: boolean }) {
  return (
    <section className={missing ? 'searching compact' : 'searching'}>
      {!missing && (
        <div className="search-pad" aria-hidden="true">
          {Array.from({ length: GRID * GRID }, (_, index) => {
            const ring = Math.max(Math.abs((index % GRID) - 7), Math.abs(~~(index / GRID) - 7));
            return <i key={index} style={{ '--ring': ring } as React.CSSProperties} />;
          })}
        </div>
      )}
      <div role="status">
        {!connected ? (
          <>
            <h1>reconnecting to blocksd</h1>
            <p>your blocks return when the daemon does. if it stays away, start the service.</p>
          </>
        ) : missing ? (
          <>
            <h1>this block is disconnected</h1>
            <p>plug it back in, or choose another block.</p>
          </>
        ) : (
          <>
            <h1>connect a ROLI Block</h1>
            <p>plug one in over USB. blocks joined to it appear alongside.</p>
          </>
        )}
      </div>
      {missing && (
        <Link className="button" to="/">
          show connected blocks
        </Link>
      )}
    </section>
  );
}
