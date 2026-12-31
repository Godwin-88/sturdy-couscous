import { Component, type ReactNode } from "react";

/** A panel that fails says so in its own place; the rest of the page keeps working. */
export default class ErrorBoundary extends Component<{ name: string; children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(e: unknown) { console.error(`${this.props.name} failed to draw`, e); }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="m-2 rounded-lg border border-slate-600 p-4 text-sm text-slate-200">
        {this.props.name} could not be shown. <button className="underline" onClick={() => this.setState({ failed: false })}>Try again</button>
      </div>
    );
  }
}
