import type { ReactNode } from 'react'

interface Props {
  title: string
  subtitle: string
  children: ReactNode
  footer: ReactNode
}

export default function AuthLayout({ title, subtitle, children, footer }: Props) {
  return (
    <main className="auth-canvas flex min-h-screen items-center justify-center px-4 py-6 sm:px-8 lg:px-12">
      <div className="grid w-full max-w-6xl overflow-hidden rounded-[2rem] border border-white/80 bg-white/70 shadow-2xl shadow-indigo-950/10 backdrop-blur-xl md:min-h-[700px] md:grid-cols-[1.05fr,0.95fr] dark:border-slate-700 dark:bg-slate-950/70">
        <section className="relative hidden flex-col overflow-hidden bg-gradient-to-br from-indigo-700 via-violet-700 to-fuchsia-600 p-10 text-white md:flex lg:p-12">
          <div className="pointer-events-none absolute -right-20 -top-16 h-72 w-72 rounded-full bg-cyan-300/20 blur-3xl" />
          <div className="pointer-events-none absolute -bottom-24 -left-20 h-80 w-80 rounded-full bg-pink-300/20 blur-3xl" />
          <div className="relative flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-white/15 text-lg font-extrabold ring-1 ring-white/30 backdrop-blur">F</div>
            <span className="font-display text-lg font-semibold tracking-tight">FinSheet Chat</span>
          </div>
          <div className="relative mt-14">
            <p className="text-xs font-bold uppercase tracking-[0.2em] text-cyan-100">A brighter way to work with Excel</p>
            <h2 className="mt-4 max-w-lg font-display text-4xl font-bold leading-[1.08] tracking-tight lg:text-5xl">
              From messy tabs to <span className="text-cyan-200">clear answers.</span>
            </h2>
            <p className="mt-5 max-w-md text-sm leading-6 text-violet-100 lg:text-base">
              Bring your workbooks together, ask questions in plain English, and follow every answer back to its source.
            </p>
          </div>
          <img
            className="relative mx-auto mt-5 w-full max-w-[480px] rounded-[2rem] drop-shadow-2xl"
            src="/workbook-hero.svg"
            alt="A spreadsheet transformed into colorful charts"
          />
          <div className="relative mt-auto flex flex-wrap gap-2 pt-6 text-xs font-semibold">
            <span className="rounded-full border border-white/25 bg-white/10 px-3 py-2 backdrop-blur">✦ Cited workbook answers</span>
            <span className="rounded-full border border-white/25 bg-white/10 px-3 py-2 backdrop-blur">↗ Exact numeric queries</span>
          </div>
        </section>

        <section className="flex items-center justify-center px-5 py-10 sm:px-10 md:px-8 lg:px-12">
          <div className="w-full max-w-md">
            <div className="mb-8 md:hidden">
              <div className="mb-8 flex items-center gap-3">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-600 via-fuchsia-600 to-orange-400 text-lg font-extrabold text-white shadow-lg shadow-fuchsia-500/20">F</div>
                <span className="font-display text-lg font-semibold">FinSheet Chat</span>
              </div>
              <img className="mx-auto mb-4 h-32 w-full object-contain" src="/workbook-hero.svg" alt="" />
            </div>
            <div className="mb-7">
              <span className="inline-flex items-center gap-2 rounded-full bg-violet-100 px-3 py-1 text-xs font-semibold uppercase tracking-wider text-violet-700 dark:bg-violet-950 dark:text-violet-300">
                <span className="h-2 w-2 rounded-full bg-gradient-to-r from-fuchsia-500 to-cyan-400" />
                Your workbook studio
              </span>
              <h1 className="mt-4 font-display text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl dark:text-white">{title}</h1>
              <p className="mt-2 text-sm leading-6 text-slate-600 dark:text-slate-400">{subtitle}</p>
            </div>
            <div className="card rounded-2xl border-white/80 bg-white/90 p-6 shadow-xl shadow-indigo-950/5 sm:p-8 dark:border-slate-700 dark:bg-slate-900/90">{children}</div>
            <p className="mt-6 text-center text-sm text-slate-600 dark:text-slate-400">{footer}</p>
          </div>
        </section>
      </div>
    </main>
  )
}
