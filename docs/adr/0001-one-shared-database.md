# One SQLite database for all circles, with a circle id on every table

Decided 2026-12-22 (#51, #68).

All circles share one SQLite database. Every table that holds a circle's data has the circle id in its key, and queries go through one layer that already knows its circle.

## Considered options

One database file per circle was recommended, because a forgotten filter then can't leak another circle's data, and deleting a circle is deleting a file. The shared database was chosen because a database per owner quickly becomes unwieldy.

## Consequences

Isolation rests on tests: one runs every route as one circle against another's data, and one fails when a new table has no circle id. Keep both. Deleting a circle means deleting its rows everywhere and then compacting the file.
