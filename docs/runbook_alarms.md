# Alarms

Set up the e-mail account once: **Settings → Connections → Alarms**. Use an app password, not your normal one.
Without it, alarms only show under **Operate → Alarms**.

After each session comes "all is well". **If it does not come, the platform or its computer is off**: start it with `./start.sh`.

| Alarm | What the platform has done | What to do |
|---|---|---|
| The kill switch is on | No new risk; exits pass | Protect → Trading switch shows the reason. Switch on again only when you understand it |
| The agent is silent | Nothing new is proposed | `./start.sh logs agent-worker`, then `./start.sh` |
| Cycles failed | Failed steps took no risk | Operate → Cycles: open the failed one and look at the red step |
| Orders got no quote | They were refused | Check the broker or data connection under Settings |
| Ledger and broker | New risk there is refused | Protect → Trading switch → compare again. A difference: see which side is right before switching on |
| The broker did not answer within 5 s, fills late | Each order is asked about again every 30 s | Look at the broker's own status page |
| Backups | Nothing | [runbook_backups.md](runbook_backups.md) |
| Disk almost full | Nothing | `docker system df`; delete what you do not need |
| The database does not answer | No cycle, no order | `./start.sh logs postgres`, then `./start.sh` |

Which statements are slow: `docker exec graphalpha-postgres sh -c 'psql -U "$POSTGRES_USER" "$POSTGRES_DB" -c "SELECT calls, round(mean_exec_time) AS ms, left(query, 90) FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 10"'`
