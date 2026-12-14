# Source cards: PostgreSQL 17 upsert, MERGE, SCD2 ranges, percentiles, advisory locks (M0.2b)
Fetched 2026-12-14. Docs version: PostgreSQL 17 (postgresql.org/docs/17/). Quotes checked against the fetched page text.
pg-1, pg-2 carried from the data-contract-gate cards (same day, WebFetch/curl verified there; 17.12).

### pg-1 ON CONFLICT DO UPDATE and EXCLUDED
claim: ON CONFLICT (cols) DO UPDATE reads the existing row by table name and the proposed row via excluded.
url: https://www.postgresql.org/docs/17/sql-insert.html
version: 17
fetched: 2026-12-14
quote: "The SET and WHERE clauses in ON CONFLICT DO UPDATE have access to the existing row using the table's name (or an alias), and to the row proposed for insertion using the special excluded table."

### pg-2 upsert atomicity
claim: ON CONFLICT DO UPDATE guarantees insert-or-update, even under high concurrency.
url: https://www.postgresql.org/docs/17/sql-insert.html
version: 17
fetched: 2026-12-14
quote: "ON CONFLICT DO UPDATE guarantees an atomic INSERT or UPDATE outcome; provided there is no independent error, one of those two outcomes is guaranteed, even under high concurrency."

### pg-3 MERGE is new in 17 for BY SOURCE and RETURNING
claim: PostgreSQL 17 added WHEN NOT MATCHED BY SOURCE and RETURNING (with merge_action()) to MERGE.
url: https://www.postgresql.org/docs/17/release-17.html (E.13.3.4 MERGE)
version: 17
fetched: 2026-12-14
quote: "Add WHEN NOT MATCHED BY SOURCE to MERGE (Dean Rasheed)" / "Allow MERGE to use the RETURNING clause (Dean Rasheed)" / "The new RETURNING function merge_action() reports on the DML that generated the row."

### pg-4 MERGE vs ON CONFLICT under concurrency, and the one-source-row rule
claim: MERGE is not interchangeable with ON CONFLICT; under concurrent inserts MERGE can raise a uniqueness violation where ON CONFLICT would run the UPDATE; a target row must join at most one source row.
url: https://www.postgresql.org/docs/17/sql-merge.html
version: 17
fetched: 2026-12-14
quote: "You may also wish to consider using INSERT ... ON CONFLICT as an alternative statement which offers the ability to run an UPDATE if a concurrent INSERT occurs."
quote2: "a target row shouldn't join to more than one data source row."
note: "unique violation on concurrent MERGE" is read from the first quote plus the usual transaction isolation rules paragraph; the page does not name the error in the concurrency paragraph. Upserts in the warehouse: prefer ON CONFLICT.

### pg-5 range type for validity and exclusion constraint
claim: tstzrange is the built-in range of timestamptz; an exclusion constraint with && forbids overlapping ranges; adding a scalar column with WITH = scopes the rule per key (per model).
url: https://www.postgresql.org/docs/17/rangetypes.html#RANGETYPES-CONSTRAINT
version: 17
fetched: 2026-12-14
quote: "Exclusion constraints allow the specification of constraints such as “non-overlapping” on a range type."
quote2: "EXCLUDE USING GIST (room WITH =, during WITH &&)" and "tstzrange — Range of timestamp with time zone"
note: Page example uses tsrange and text room; the same shape with tstzrange and a model column is our inference. Element-contains operator: functions-range Table 9.56 (https://www.postgresql.org/docs/17/functions-range.html) lists `anyrange @> anyelement -> boolean` ("Does the range contain the element?"); its example uses tsrange/timestamp, and tstzrange @> timestamptz follows from the polymorphic signature (inference).

### pg-6 btree_gist for equality in a GiST exclusion constraint
claim: the btree_gist extension provides B-tree equivalent GiST operator classes (text, varchar, int, timestamptz, uuid ...) so WITH = can sit beside && in one EXCLUDE.
url: https://www.postgresql.org/docs/17/btree-gist.html
version: 17
fetched: 2026-12-14
quote: "btree_gist provides GiST index operator classes that implement B-tree equivalent behavior for the data types"
quote2: "This may be useful in combination with an exclusion constraint, as described below."
quote3 (rangetypes.html): "You can use the btree_gist extension to define exclusion constraints on plain scalar data types, which can then be combined with range exclusions"
note: Whether GiST has no default class for scalars: docs do not say (not claimed). CREATE EXTENSION btree_gist syntax not re-quoted.

### pg-7 percentile_cont for p95
claim: percentile_cont(0.95) WITHIN GROUP (ORDER BY x) computes the interpolated continuous percentile; the array form returns several.
url: https://www.postgresql.org/docs/17/functions-aggregate.html#FUNCTIONS-ORDEREDSET-TABLE
version: 17
fetched: 2026-12-14
quote: "Computes the continuous percentile, a value corresponding to the specified fraction within the ordered set of aggregated argument values. This will interpolate between adjacent input items if needed."
quote2: "percentile_cont ( fraction double precision ) WITHIN GROUP ( ORDER BY double precision ) → double precision"

### pg-8 advisory locks
claim: Application-defined advisory locks; transaction-level ones (pg_advisory_xact_lock, pg_try_advisory_xact_lock) release at transaction end with no explicit unlock; session-level survive rollback.
url: https://www.postgresql.org/docs/17/explicit-locking.html#ADVISORY-LOCKS
version: 17
fetched: 2026-12-14
quote: "Transaction-level lock requests, on the other hand, behave more like regular lock requests: they are automatically released at the end of the transaction, and there is no explicit unlock operation."
quote2: "pg_advisory_xact_lock ( key bigint ) → void" and "pg_try_advisory_xact_lock ( key bigint ) → boolean" (https://www.postgresql.org/docs/17/functions-admin.html#FUNCTIONS-ADVISORY-LOCKS)

### pg-9 Docker image tag
claim: Docker Official Image `postgres:17` (17.12 per the prior card; not re-fetched in this run).
url: https://hub.docker.com/_/postgres
version: 17.12 (carried)
fetched: 2026-12-14 (carried)
quote: "`17.12`, `17`, `17.12-trixie`, `17-trixie`"
note: unverified in this run; re-check before pinning.
