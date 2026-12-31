// Starts a relay with the settings saved on the platform's Settings page, and restarts it when
// they change. Without the platform, or before anything is saved, the values of .env are used.
// usage: node boot.mjs <connector id> <entry file>
import { createHmac } from "node:crypto";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const [service, entry] = process.argv.slice(2);
const master = (process.env.CREDENTIALS_MASTER_KEY ?? "").trim();
const url = `${process.env.SETTINGS_API_URL ?? "http://api:8000"}/api/settings/service/${service}`;
const token = master && createHmac("sha256", master).update("graphalpha-relay").digest("hex");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function load() {
  const r = await fetch(url, { headers: { "x-relay-token": token }, signal: AbortSignal.timeout(5000) });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

let first = null;
for (let i = 0; master && i < 30 && first === null; i++) {
  try { first = await load(); } catch (e) {
    if (i === 0) console.log(`[boot] waiting for the platform's settings (${e.message})`);
    await sleep(2000);
  }
}
if (first === null) console.log("[boot] settings not reachable: using .env");
Object.assign(process.env, first ?? {});
if (master) {
  const seen = JSON.stringify(first ?? {});
  setInterval(async () => {
    try {
      if (JSON.stringify(await load()) !== seen) {
        console.log("[boot] settings changed: restarting");
        process.exit(0); // Docker starts it again
      }
    } catch { /* the platform is restarting: keep running */ }
  }, 15000).unref();
}
await import(pathToFileURL(resolve(entry)).href);
