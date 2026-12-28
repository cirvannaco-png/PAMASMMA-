import Link from "next/link";

export default function OfflinePage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-[#04040D] px-6 text-[#D0D0EC]">
      <section className="w-full max-w-md rounded-3xl border border-[#242447] bg-[#08081A] p-8 text-center">
        <div className="text-xs font-extrabold tracking-[0.32em] text-[#F0F0F8]">PAMASMMA</div>
        <div className="mt-8 text-3xl font-semibold text-[#ECECF8]">You’re offline.</div>
        <p className="mt-4 text-sm leading-7 text-[#8585A8]">
          Your connection is unavailable. Previously opened project and contact data may be available
          from this device’s encrypted local cache. Queued contact and task changes will sync when
          you reconnect. Private conversations, authentication pages and API responses are never
          cached by the service worker.
        </p>
        <div className="mt-7 flex flex-wrap justify-center gap-3">
          <Link href="/projects" className="inline-flex rounded-xl border border-white/10 px-4 py-3 text-sm font-semibold text-[#D0D0EC]">Open cached projects</Link>
          <Link href="/contacts" className="inline-flex rounded-xl border border-white/10 px-4 py-3 text-sm font-semibold text-[#D0D0EC]">Open contacts</Link>
          <Link href="/" className="inline-flex rounded-xl border border-[#6B3FFB80] bg-[#6B3FFB] px-4 py-3 text-sm font-semibold text-white">Try again</Link>
        </div>
      </section>
    </main>
  );
}
