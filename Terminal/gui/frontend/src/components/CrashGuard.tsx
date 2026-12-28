import { Component, type ReactNode } from "react";
import { CopyButton } from "./Copy";
import { Head } from "./ui";

interface Props {
  /** A change of this value, such as another page, gives the content a new start. */
  resetOn?: unknown;
  children: ReactNode;
}

/** Says what went wrong where an error would leave an empty page. */
export class CrashGuard extends Component<Props, { error: Error | null }> {
  override state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  override componentDidUpdate(previous: Props) {
    if (this.state.error && previous.resetOn !== this.props.resetOn) this.setState({ error: null });
  }

  override render() {
    const { error } = this.state;
    if (!error) return this.props.children;
    return (
      <section className="crash" role="alert">
        <Head title="This page stopped working">
          <CopyButton content={`${error.message}\n${error.stack ?? ""}`} label="Copy details" />
          <button type="button" className="primary" onClick={() => window.location.reload()}>Reload the page</button>
        </Head>
        <p>If that does not help, press Ctrl+C in the terminal of YAADO and start it again. Saved vehicles and runs are safe.</p>
        <p className="problem">{error.message}</p>
      </section>
    );
  }
}
