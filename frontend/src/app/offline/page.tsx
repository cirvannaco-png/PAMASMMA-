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
        <Link href="/" className="mt-7 inline-flex rounded-xl border border-[#6B3FFB80] bg-[#6B3FFB] px-5 py-3 text-sm font-semibold text-white">
          Try again
        </Link>
      </section>
    </main>
  );
}
