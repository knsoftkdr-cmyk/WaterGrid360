import { AlertTriangle, RotateCcw } from 'lucide-react'
import { Component, type ErrorInfo, type ReactNode } from 'react'

type Props = { children: ReactNode; label?: string; compact?: boolean; resetKey?: string }
type State = { error: Error | null }

/**
 * Stops one broken part of the screen from blanking the whole app: shows what went wrong and a retry button,
 * and logs the error to the console for debugging. A new resetKey (e.g. the page path) clears the error.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: Error): State {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error(`[${this.props.label ?? 'screen'}]`, error, info.componentStack)
  }

  componentDidUpdate(prev: Props) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null })
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    const retry = () => this.setState({ error: null })
    if (this.props.compact) {
      return (
        <div className="fixed bottom-5 right-5 z-[55] max-w-[420px] rounded-2xl bg-red-50 px-4 py-2.5 text-[12.5px] text-red-700 shadow-xl ring-1 ring-red-200">
          <div className="flex items-center gap-2">
            <AlertTriangle size={15} /> {this.props.label ?? 'This part'} stopped working.
            <button type="button" onClick={retry} className="font-semibold underline">Reopen</button>
          </div>
          <p className="mt-1 break-words font-mono text-[11px] text-red-600">{error.message.slice(0, 300)}</p>
        </div>
      )
    }
    return (
      <div className="mx-auto max-w-xl rounded-xl border border-red-200 bg-red-50/60 p-5 text-sm text-red-800">
        <p className="flex items-center gap-2 font-semibold"><AlertTriangle size={16} /> This page could not be shown.</p>
        <p className="mt-1.5 break-words font-mono text-[12px] text-red-700">{error.message}</p>
        <button type="button" onClick={retry}
          className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-[13px] font-semibold text-red-700 ring-1 ring-red-200 hover:bg-red-50">
          <RotateCcw size={14} /> Try again
        </button>
      </div>
    )
  }
}
