import type { Idea } from "@/lib/api";
import { sectionUrl } from "@/lib/nav";

/** The reason of a refusal without the code and address in front of it. */
export const said = (e: unknown) => { const t = (e as Error).message.replace(/^\d{3} .*?: /, ""); return t.charAt(0).toUpperCase() + t.slice(1); };

/** Where the next step is done. Undefined: on the page of the idea itself. */
export function placeOf(i: Idea): { to?: string; label: string } {
  const r = i.next.ref ?? undefined;
  switch (i.next.do) {
    case "test": return { to: `${sectionUrl("backtest", "new")}?idea=${i.id}&names=${encodeURIComponent(i.symbol)}`, label: "Make the test" };
    case "see_test": return { to: sectionUrl("backtest", r), label: "Open the test" };
    case "approve": return { to: sectionUrl("controls", "approvals", r), label: "Open the order" };
    case "order": case "refused": return { to: sectionUrl("orders", "all", r), label: "Open the order" };
    default: return { label: "Open the idea" };
  }
}
