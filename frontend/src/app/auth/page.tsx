"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import toast from "react-hot-toast";

import { auth } from "@/lib/api";
import { useAuth } from "@/hooks/useAuth";
import { useAuthStore } from "@/lib/store";
import { TOTPSetup } from "@/components/auth/TOTPSetup";

export default function AuthPage() {
  const router = useRouter();
  const { isAuthenticated, setAuth } = useAuthStore();
  const { isRestoring } = useAuth();
  const [token, setToken] = useState("");
  const [firstAccessCode, setFirstAccessCode] = useState("");
  const [googleLoading, setGoogleLoading] = useState(false);
  const [googleCompleting, setGoogleCompleting] = useState(false);
  const googleTicketStarted = useRef(false);
  const [loading, setLoading] = useState(false);
  const [apiStatus, setApiStatus] = useState<"waking" | "ready" | "failed">("waking");
  const [wakeAttempt, setWakeAttempt] = useState(0);
  const [showEnrollment, setShowEnrollment] = useState(false);
  const [enrollmentToken, setEnrollmentToken] = useState("");

  useEffect(() => {
    if (!isRestoring && isAuthenticated) router.replace("/dashboard");
  }, [isAuthenticated, isRestoring, router]);

  // Google returns only a short-lived, single-use ticket. Exchange it for the
  // normal PAMASMMA session before removing all OAuth material from the URL.
  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.slice(1));
    const ticket = params.get("google_ticket");
    const googleError = params.get("google_error");
    if (googleError) {
      toast.error(googleError);
      router.replace("/auth");
      return;
    }
    if (!ticket || googleTicketStarted.current) return;
    googleTicketStarted.current = true;
    setGoogleCompleting(true);
    void auth.googleComplete(ticket).then((session) => {
      setAuth(session.user_id, session);
      toast.success("Google account authenticated");
      router.replace("/dashboard");
    }).catch((error) => {
      toast.error(error instanceof Error ? error.message : "Google sign-in failed");
      router.replace("/auth");
    }).finally(() => setGoogleCompleting(false));
  }, [router, setAuth]);

  // Wake the free API while the founder enters their credential. This is
  // deliberately non-blocking and uses /health/live, not DB/cache probes.
  // Enrollment status is fetched only if the founder opens recovery.
  useEffect(() => {
    let cancelled = false;
    void auth.warmup().then(() => {
      if (!cancelled) setApiStatus("ready");
    }).catch(() => {
      if (!cancelled) setApiStatus("failed");
    });
    return () => { cancelled = true; };
  }, [wakeAttempt]);

  const handleLogin = async (submittedToken: string) => {
    if (apiStatus !== "ready") {
      toast.error("PAMASMMA is not ready yet. Wake the API before signing in.");
      return;
    }
    if (!submittedToken) {
      toast.error("Enter your founder bootstrap token.");
      return;
    }
    setLoading(true);
    try {
      // Credentials are submitted only after the API readiness probe succeeds.
      const session = await auth.bootstrapLogin(submittedToken);
      setAuth(process.env.NEXT_PUBLIC_FOUNDER_USER_ID ?? "kelson-mwangi-cirvanna", session);
      setToken("");
      toast.success("PAMASMMA access granted");
      router.replace("/dashboard");
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Founder authentication failed");
    } finally {
      setLoading(false);
    }
  };


  const handleGoogleLogin = async () => {
    setGoogleLoading(true);
    try {
      const result = await auth.googleStart(firstAccessCode.trim() || undefined);
      window.location.assign(result.authorization_url);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : "Unable to start Google sign-in");
      setGoogleLoading(false);
    }
  };

  // Session restoration is opportunistic. Never make the sign-in form wait for
  // a sleeping API or an expired refresh token; a restored session still
  // redirects as soon as useAuth confirms it.
  if (isAuthenticated) {
    return (
      <main className="grid min-h-screen place-items-center bg-[#04040D] px-6 text-[#6D6DA0]">
        <div className="font-mono text-xs tracking-[0.24em]">OPENING PAMASMMA…</div>
      </main>
    );
  }

  return (
    <main className="pamasmma-page min-h-screen bg-[#04040D] px-6 py-10 text-[#D0D0EC]">
      <div className="mx-auto flex min-h-[80vh] max-w-md items-center">
        <div className="pamasmma-auth-card w-full rounded-3xl border border-[#222243] bg-[#07071A] p-7 shadow-[0_30px_90px_rgba(0,0,0,.35)] sm:p-8">
          <div className="mb-7 flex items-center gap-3"><img src="/brand/pamasmma-mark.webp" alt="PAMASMMA official logo" className="h-12 w-12 rounded-2xl shadow-[0_0_28px_rgba(161,138,255,.18)]" /><div><div className="text-xs font-extrabold tracking-[.24em] text-[#f5f0e8]">PAMASMMA</div><div className="mt-1 font-mono text-[8px] tracking-[.18em] text-[#dfbd78]">PRIME · SECURE ACCESS</div></div></div><Link href="/" className="font-mono text-[9px] tracking-[0.24em] text-[#91879c] hover:text-[#dfbd78]">← PUBLIC GATEWAY</Link>
          <div className="mt-8 font-mono text-[9px] tracking-[0.24em] text-[#8D77FF]">SECURE ACCESS</div>
          <h1 className="mt-3 text-3xl font-semibold text-[#F0F0F8]">Welcome to PAMASMMA.</h1>
          <p className="mt-3 text-sm leading-7 text-[#777796]">
            Ordinary users sign in with Google. Founder access remains separate and is available below.
          </p>
          <p className="mt-3 rounded-xl border border-[#25254A] bg-[#0A0A20] px-4 py-3 text-xs leading-6 text-[#9999B8]">
            Founder only — this token is never fetched from the API or exposed in the browser. Copy the existing value from the production Render API service environment (the API service used by this app) as <span className="font-mono text-[#D0D0EC]">PAMASMMA_BOOTSTRAP_TOKEN</span>. The older <span className="font-mono text-[#D0D0EC]">founder_bootstrap_token</span> name is also accepted for compatibility. If you no longer have either value, use the documented short-lived founder enrollment recovery procedure while initial setup remains open.
          </p>
          {(
            <div className="mt-5 rounded-xl border border-[#25254A] bg-[#0A0A20] p-4">
              <button
                type="button"
                onClick={() => {
                  if (showEnrollment) {
                    setShowEnrollment(false);
                    return;
                  }
                  void auth.status(process.env.NEXT_PUBLIC_FOUNDER_USER_ID ?? "kelson-mwangi-cirvanna")
                    .then((status) => {
                      if (status.setup_required) setShowEnrollment(true);
                      else toast.error("Initial founder setup is already complete.");
                    })
                    .catch((error) => toast.error(error instanceof Error ? error.message : "Unable to check enrollment status."));
                }}
                className="text-xs font-semibold text-[#BBAEFF] hover:text-[#D8D0FF]"
              >
                {showEnrollment ? "Use existing founder token" : "Use one-time enrollment recovery"}
              </button>
              {showEnrollment && (
                <div className="mt-4 space-y-3">
                  <p className="text-xs leading-6 text-[#9999B8]">
                    Enter the 15-minute, single-use credential issued by the trusted operator command. It is not the reusable Render bootstrap secret.
                  </p>
                  <input
                    type="password"
                    value={enrollmentToken}
                    onChange={(event) => setEnrollmentToken(event.target.value)}
                    autoComplete="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    placeholder="One-time enrollment credential"
                    className="w-full rounded-2xl border border-[#25254A] bg-[#07071A] px-4 py-3 text-sm text-[#E6E6F5] outline-none placeholder:text-[#44446C] focus:border-[#6B3FFB]"
                  />
                  {enrollmentToken.trim() && (
                    <TOTPSetup
                      userId={process.env.NEXT_PUBLIC_FOUNDER_USER_ID ?? "kelson-mwangi-cirvanna"}
                      username={process.env.NEXT_PUBLIC_FOUNDER_USERNAME ?? "kelson@cirvanna.co"}
                      enrollmentToken={enrollmentToken.trim()}
                      onComplete={(_secret, tokens) => {
                        setAuth(process.env.NEXT_PUBLIC_FOUNDER_USER_ID ?? "kelson-mwangi-cirvanna", tokens);
                        setEnrollmentToken("");
                        toast.success("Founder authentication configured");
                        router.replace("/dashboard");
                      }}
                    />
                  )}
                </div>
              )}
            </div>
          )}

          <div className="mt-7 rounded-2xl border border-[#29264F] bg-[#0A0A20] p-5">
            <div className="font-mono text-[9px] tracking-[0.2em] text-[#8D77FF]">ORDINARY USER ACCESS</div>
            <h2 className="mt-2 text-lg font-semibold text-[#F0F0F8]">Continue with Google</h2>
            <p className="mt-2 text-xs leading-6 text-[#9999B8]">
              First-time users enter the temporary access digit once. Returning users can leave it blank and sign in directly with Google.
            </p>
            <label htmlFor="first-access-code" className="mt-4 mb-2 block text-xs text-[#9999B8]">First-time access digit</label>
            <input
              id="first-access-code"
              type="password"
              value={firstAccessCode}
              onChange={(event) => setFirstAccessCode(event.target.value.replace(/\D/g, "").slice(0, 1))}
              inputMode="numeric"
              maxLength={1}
              autoComplete="off"
              placeholder="Enter 5 only for first login"
              className="w-full rounded-xl border border-[#25254A] bg-[#07071A] px-4 py-3 text-sm text-[#E6E6F5] outline-none placeholder:text-[#555575] focus:border-[#6B3FFB]"
            />
            <button
              type="button"
              onClick={() => void handleGoogleLogin()}
              disabled={googleLoading || googleCompleting}
              className="mt-4 flex w-full items-center justify-center gap-3 rounded-xl bg-[#F2F0FF] px-4 py-3.5 text-sm font-bold text-[#171329] transition hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
            >
              <span className="grid h-5 w-5 place-items-center rounded-full bg-white font-bold text-[#4285F4]">G</span>
              {googleCompleting ? "Completing Google sign-in…" : googleLoading ? "Opening Google…" : "Continue with Google"}
            </button>
            <p className="mt-3 text-[10px] leading-5 text-[#777796]">
              Google accounts only. Each ordinary account receives two successful logins in total. Session refreshes do not use another login.
            </p>
          </div>

          <form className="mt-7" onSubmit={(event) => { event.preventDefault(); void handleLogin(token.trim()); }}>
            <label htmlFor="founder-token" className="mb-2 block text-xs text-[#9999B8]">Founder bootstrap token</label>
            <input
              id="founder-token"
              name="token"
              type="password"
              value={token}
              maxLength={256}
              onChange={(event) => setToken(event.target.value)}
              autoComplete="current-password"
              autoCapitalize="none"
              spellCheck={false}
              placeholder="Founder bootstrap token"
              aria-describedby="founder-token-help"
              className="w-full rounded-2xl border border-[#25254A] bg-[#0A0A20] px-4 py-4 text-sm text-[#E6E6F5] outline-none placeholder:text-[#44446C] focus:border-[#6B3FFB]"
            />
            <p id="founder-token-help" className="mt-2 text-[10px] leading-5 text-[#777796]">Maximum 256 characters. Paste the exact production secret; surrounding spaces are trimmed.</p>
            <button
              type="submit"
              disabled={loading || apiStatus !== "ready"}
              className="mt-4 w-full rounded-2xl bg-[#6B3FFB] px-4 py-3.5 text-sm font-bold text-white transition hover:bg-[#7951FF] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? "Verifying founder access…" : apiStatus === "waking" ? "Waking up PAMASMMA…" : apiStatus === "failed" ? "API unavailable — retry wake-up" : "Enter PAMASMMA →"}
            </button>
          </form>
          {apiStatus !== "ready" && (
            <div className="mt-3 text-center" aria-live="polite">
              <p role="status" className="text-[11px] leading-5 text-[#9999B8]">
                {apiStatus === "waking"
                  ? "Starting the free API. This can take up to 90 seconds after inactivity; your token has not been submitted."
                  : "The API did not become ready. Your token has not been submitted."}
              </p>
              {apiStatus === "failed" && (
                <button type="button" onClick={() => { setApiStatus("waking"); setWakeAttempt((attempt) => attempt + 1); }} className="mt-2 text-xs font-semibold text-[#BBAEFF] hover:text-[#D8D0FF]">
                  Retry API wake-up
                </button>
              )}
            </div>
          )}
          {loading && (
            <p role="status" aria-live="polite" className="mt-3 text-center text-[11px] leading-5 text-[#9999B8]">
              API is ready. Verifying your founder credential…
            </p>
          )}
          <p className="mt-5 text-center text-[10px] leading-5 text-[#555575]">
            The token is sent directly to the API and is not saved in browser storage.
          </p>
          <div className="mt-6 border-t border-[#17172F] pt-5 text-center">
            <Link href="/" className="text-[10px] text-[#4C4C72] transition hover:text-[#76769D]">Return to public gateway</Link>
          </div>
        </div>
      </div>
    </main>
  );
}
