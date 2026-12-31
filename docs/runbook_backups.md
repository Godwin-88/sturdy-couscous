# Runbook: backups and restore

**Promise:** at most 5 minutes of records lost, back within 30 minutes (plan PAR1).

## What runs by itself

| What | When | Kept |
|---|---|---|
| Change log (every booking) | when a file is full, at least every 5 minutes | from the first base backup of the last 14 days |
| Base backup of the whole database | at 02:00 UTC, or as soon as the computer is on again | 14 days, 8 weeks, 12 months |
| Dump, a second and independent form | the same, and before every table change at a start | the same |
| Restore test: the newest backup is restored beside the live database and compared row by row; 20 decisions are replayed by the risk engine | every 7 days | - |

- Folder: `BACKUP_DIR` in `.env` (first start: `~/graphalpha-backups`). It is private to the database user.
- State and alarms: `GET /trading/backups`. The agent logs each alarm as critical once a cycle.
- **There is one copy only, on this computer's disk.** A lost disk loses the backups too, until a second place is chosen.
- Not backed up: Redis (copies only) and `.env` (secrets: keep your own copy). The knowledge graph is rebuilt from
  files, and learned skill is written back from the ledger. A change made by hand with `/graph/edit` is not saved.

## Restore

```bash
./start.sh backups                                  # what there is
./start.sh restore                                  # up to the last archived change
./start.sh restore --to "2027-01-03 14:05:00"       # to a moment (UTC), e.g. just before a mistake
./start.sh restore --from 7725436928633131042       # when there are backups of more than one database
```

1. Everything stops. The files that stand there now are moved to `replaced/` in the backup folder, never deleted.
2. The backup is put in place, and the change log is played up to the chosen moment.
3. The kill switch goes on before the agent starts.
4. Fills made after the backup are missing from the ledger. Run a comparison (`POST /trading/reconcile`), book what it
   names (`/trading/positions/adopt`), and compare again. Only after a clean comparison can the kill switch be turned off.

## When an alarm says …

| Alarm | Do |
|---|---|
| archiving … fails | Check the space in `BACKUP_DIR` and `docker logs graphalpha-postgres`. The database keeps every file until it is archived, so its own disk fills. |
| exists with other content | Two servers write to one folder, or a file was changed. Keep both, and find out which server is the right one. |
| the last restore test failed | Assume that the backup is useless. `docker exec graphalpha-postgres-backup gosu postgres sh /backup-scripts/backup.sh now`, then `… test`. |
| restored decisions replay differently | The engine or the stored request changed. Do not trade before this is explained. |


## Keys saved in Settings

The database and its backups hold the keys of your brokers and AI services only in encrypted form. The key that opens
them, `CREDENTIALS_MASTER_KEY`, is in `.env` and on purpose not in any backup. Keep a copy of `.env` in a safe place
apart from the backups. If it is lost, the platform still starts; Settings then asks for each key again.
