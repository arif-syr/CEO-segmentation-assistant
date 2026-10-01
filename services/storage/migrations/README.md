# Schema migrations

Numbered SQL files (`002_name.sql`, `003_name.sql`, ...) applied by the API at
startup, in name order, each in one transaction. Applied names are recorded in
the `schema_migrations` table, so each file runs once per database.

- Never edit a file that has been applied; add a new one.
- `../init/001_init.sql` only runs on an empty database; it is not repeated here.
