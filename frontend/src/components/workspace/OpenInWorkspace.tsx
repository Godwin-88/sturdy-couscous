import { Link } from "react-router-dom";
import clsx from "clsx";
import { LayoutGrid } from "lucide-react";

/** A name as the charts write it: BTC/USD is BTC-USD, BRK.B is BRK-B. */
export const chartCode = (symbol: string) => symbol.trim().toUpperCase().replace("/", "-").replace(/\.([A-Z])$/, "-$1");
export const workspaceOf = (symbol: string, about?: "options") => `/workspace?focus=${encodeURIComponent(chartCode(symbol))}${about ? `&about=${about}` : ""}`;
/** The days of one contract, or of up to four together: price, implied volatility and each Greek. */
export const contractsIn = (codes: string[]) => `/workspace?focus=${encodeURIComponent(codes.join(","))}`;

/** The way from any picture of a name's prices to the workspace of that name. Without `text` it is the icon alone. */
export default function OpenInWorkspace({ symbol, text, className, about, contracts }: { symbol: string; text?: string; className?: string; about?: "options"; contracts?: string[] }) {
  const says = contracts ? `Chart the price and the Greeks of ${symbol} day by day` : about ? `Open the options of ${symbol} in the workspace` : `Open ${symbol} in the workspace`;
  return <Link to={contracts ? contractsIn(contracts) : workspaceOf(symbol, about)} title={says} aria-label={text ? undefined : says} data-testid="open-in-workspace" onClick={e => e.stopPropagation()}
    className={clsx(className ?? "rounded p-1.5 text-slate-400 hover:bg-slate-700 hover:text-slate-100", "inline-flex shrink-0 items-center gap-1.5")}><LayoutGrid size={14} aria-hidden />{text}</Link>;
}
