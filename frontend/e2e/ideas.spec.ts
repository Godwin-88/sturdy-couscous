import { expect, test } from "@playwright/test";
import pg from "pg";

/** One idea from Today to its lesson. Only the broker is missing: its two answers are written into the database. */
const db = new pg.Client({ connectionString: process.env.E2E_DATABASE_URL });
test.beforeAll(async () => { await db.connect(); });
test.afterAll(async () => { await db.end(); });

async function filled(side: "buy" | "sell", price: number): Promise<string> {
  const id = `e2e-${side}-${Date.now()}`;
  await db.query("INSERT INTO orders (client_order_id, agent_name, symbol, side, quantity, state, filled_qty, avg_fill_price) VALUES ($1, 'manual', 'SPY', $2, 1, 'filled', 1, $3)", [id, side, price]);
  await db.query("INSERT INTO fills (client_order_id, fill_id, quantity, price, fee) VALUES ($1, 'f1', 1, $2, 0.5)", [id, price]);
  if (side === "buy") await db.query("INSERT INTO positions (ticker, direction, quantity, avg_entry_price, current_price, venue) VALUES ('SPY', 'buy', 1, $1, $1, 'alpaca')", [price]);
  else await db.query("UPDATE positions SET status = 'closed', quantity = 0, closed_at = now() WHERE ticker = 'SPY' AND status = 'open'");
  return id;
}

test("an idea is led from the sentence to the lesson", async ({ page }) => {
  const broken: string[] = [];
  page.on("pageerror", e => broken.push(e.message));
  await page.route("**/signals/place", async route => {
    const o = route.request().postDataJSON();
    if (o.preview) return route.fulfill({ json: { preview: true, proposal_token: "t", risk_preview: { ref_price: 100, estimated_notional_usd: 100, estimated_fee_usd: 0.5, note: "" } } });
    const price = o.direction === "buy" ? 100 : 110;
    await route.fulfill({ json: { client_order_id: await filled(o.direction, price), status: "filled", mode: "paper", ticker: "SPY", direction: o.direction, quantity: 1, filled_qty: 1, fill_price: price } });
  });
  const next = page.getByTestId("next-step");

  await page.goto("/today");
  const today = page.getByTestId("your-idea");
  await expect(today).toContainText("Write down what you expect");
  await today.getByRole("link", { name: "Write an idea" }).click();

  await page.getByLabel("Stock, fund or coin").fill("SPY");
  await page.getByRole("textbox", { name: "What you expect" }).fill("SPY ends higher within 20 trading days");
  await page.getByLabel("Why should that happen?").fill("It has risen for months");
  await page.getByRole("textbox", { name: "What would prove you wrong" }).fill("A close below 90");
  await page.getByLabel("Get out as wrong at").fill("130");
  await page.getByLabel("Get out as done at").fill("120");
  await page.getByRole("button", { name: "Write it down" }).click();
  await expect(page.getByRole("alert")).toHaveText(/^The price at which you are wrong .* the wrong way round$/);
  await page.getByLabel("Get out as wrong at").fill("90");
  await page.getByRole("button", { name: "Write it down" }).click();

  await expect(next).toContainText("Test signals on SPY");
  await expect(next.getByRole("link", { name: "Make the test" })).toHaveAttribute("href", /\/research\/backtests\/new\?idea=.+&names=SPY/);
  const idea = page.url();

  await db.query(`INSERT INTO backtest_runs (name, state, spec, start_date, end_date, result) VALUES ('SPY signals', 'done', '{"names": ["SPY"]}', '2019-01-01', '2024-12-31',
                  '{"verdict": {"word": "Not proven", "tone": "warn", "says": "2 checks are against it."}, "record": {"sharpe": 0.3, "sharpe_error": 0.4, "total_return": 0.2, "annual_return": 0.03, "drawdown": {"depth": 0.1}},
                    "market": {"total_return": 0.9}, "variants": [{"trades": 12}], "chosen": 0, "trusted": {}, "opened": false}')`);
  await page.reload();
  await page.getByLabel("Link a test").selectOption({ label: "SPY signals" });
  await expect(next).toContainText("Not proven");

  await next.getByRole("button", { name: "Trade it" }).click();
  const ticket = page.getByRole("dialog");
  await ticket.getByLabel("How many").fill("1");
  await ticket.getByRole("button", { name: "Check the order" }).click();
  await ticket.getByRole("button", { name: /^Send/ }).click();
  await ticket.getByRole("button", { name: "Close" }).last().click();
  await expect(page.getByTestId("idea")).toContainText("Buy 1 SPY");
  await expect(page.getByRole("button", { name: "Change" })).toHaveCount(0);

  await page.getByRole("button", { name: "End the position" }).click();
  await ticket.getByLabel("Why?").fill("The plan says so");
  await ticket.getByRole("button", { name: "Check the order" }).click();
  await ticket.getByRole("button", { name: /^Send/ }).click();
  await ticket.getByRole("button", { name: "Close" }).last().click();
  await expect(next).toContainText("Write down what you learned");
  await expect(page.getByTestId("idea")).toContainText("$9.00");

  await page.goto("/today");
  await expect(today).toContainText("Write down what you learned");
  await today.getByRole("link", { name: "Open the idea" }).click();
  await expect(page).toHaveURL(idea);
  await next.getByRole("button", { name: "Right" }).click();
  await next.getByRole("textbox", { name: "What you learned" }).fill("Waiting for the plan paid");
  await next.getByRole("button", { name: "Finish the idea" }).click();
  await expect(page.getByTestId("idea")).toContainText("Waiting for the plan paid");
  await expect(next).toHaveCount(0);

  await page.goto("/research/experiments");
  await expect(page).toHaveURL(/\/research\/ideas$/);
  await expect(page.getByText("1 finished: 1 right")).toBeVisible();
  expect(broken).toEqual([]);
});

test("every menu page opens without an error", async ({ page }) => {
  const broken: string[] = [];
  page.on("pageerror", e => broken.push(`${page.url()}: ${e.message}`));
  page.on("requestfailed", r => { if (r.failure()?.errorText !== "net::ERR_ABORTED") broken.push(`${page.url()}: no answer from ${r.url()}`); });
  page.on("response", r => { if (r.status() === 500) broken.push(`${page.url()}: ${r.url()} failed`); });
  for (const path of ["/today", "/workspace", "/invest/assets", "/invest/orders", "/invest/options", "/invest/holdings", "/protect/limits", "/research/ideas", "/research/backtests", "/results/days", "/operate/health", "/settings/connections"]) {
    await page.goto(path);
    await expect(page.locator("main")).not.toBeEmpty();
    await expect(page.getByTestId("not-found")).toHaveCount(0);
  }
  expect(broken).toEqual([]);
});
