// The rows of a list at full width: name, status, a timing note, cost, length. One markup for every list (rail and
// metro indexes, a corridor's packages, a city's lines). On phones a row stacks; from tablet up it is a table-like
// grid under RowsHead. No hooks: usable from server pages and client lists alike.
export function RowsHead({cols}: {cols: [name: string, status: string, note: string, cost: string, length: string]}) {
  return (
    <div className="f-rows-head" aria-hidden="true">
      <span>{cols[0]}</span>
      <span>{cols[1]}</span>
      <span>{cols[2]}</span>
      <span className="num">{cols[3]}</span>
      <span className="num">{cols[4]}</span>
    </div>
  );
}

export function RowCells({
  name,
  sub,
  extra,
  status,
  note,
  noteLate,
  notePrefix,
  cost,
  costNote,
  len,
  notKnown,
}: {
  name: React.ReactNode;
  sub?: React.ReactNode;
  /** one more line under the name (a progress bar) */
  extra?: React.ReactNode;
  status: React.ReactNode;
  /** the timing note: "2 yr 7 mo", "Opened on time" */
  note?: string | null;
  noteLate?: boolean;
  /** said before the note on phones, where the column heading is not shown ("Late by") */
  notePrefix?: string | null;
  cost: string | null;
  costNote?: string | null;
  len?: string | null;
  /** the words for a missing cost */
  notKnown: string;
}) {
  return (
    <>
      <span className="f-row-main">
        <span className="f-row-name" data-vt-title="">{name}</span>
        {sub ? <span className="f-row-sub">{sub}</span> : null}
        {extra}
      </span>
      <span className="f-row-status">{status}</span>
      <span className={'f-row-late' + (noteLate ? ' is-late' : '')}>
        {note ? (
          <>
            {notePrefix ? <span className="f-row-k">{notePrefix} </span> : null}
            {note}
          </>
        ) : null}
      </span>
      <span className="f-row-cost num">
        {cost ?? <span className="is-none">{notKnown}</span>}
        {costNote ? <span className="f-row-sub">{costNote}</span> : null}
      </span>
      <span className="f-row-len num">{len ?? null}</span>
    </>
  );
}
