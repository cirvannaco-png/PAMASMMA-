import Link from "next/link";

export default function OfflinePage() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-[#04040D] px-6 text-[#D0D0EC]">
      <section className="w-full max-w-md rounded-3xl border border-[#242447] bg-[#08081A] p-8 text-center">
        <div className="text-xs font-extrabold tracking-[0.32em] text-[#F0F0F8]">PAMASMMA</div>
        <div className="mt-8 text-3xl font-semibold text-[#ECECF8]">You’re offline.</div>
        <p className="mt-4 text-sm leading-7 text-[#8585A8]">
          Your connection is unavailable. Reconnect to continue securely. For your protection,
          PAMASMMA does not cache private conversations, authentication pages, or API responses. Project changes you explicitly queue are encrypted in this browser and can be synchronised when you return online.
        </p>
        <div className="mt-7 flex flex-wrap justify-center gap-3">
          <Link href="/offline-workspace" className="inline-flex rounded-xl border border-[#D8B76A]/40 px-5 py-3 text-sm font-semibold text-[#D8B76A]">
            Open cached workspace
          </Link>
          <Link href="/" className="inline-flex rounded-xl border border-[#6B3FFB80] bg-[#6B3FFB] px-5 py-3 text-sm font-semibold text-white">
            Try again
          </Link>
        </div>
      </section>
    </main>
  );
}
