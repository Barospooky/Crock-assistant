"use client";
import { signIn } from "next-auth/react";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { Sparkles, AudioLines, Check } from "lucide-react";
export default function Login() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <main className="login-page">
      <section className="login-story">
        <div className="brand">
          <span className="brand-icon">
            <AudioLines size={24} />
          </span>
          daily assistant<span className="brand-dot">.</span>
        </div>
        <div>
          <span className="eyebrow">A LITTLE CLARITY, EVERY DAY</span>
          <h1>
            Good work starts
            <br />
            with a clear mind.
          </h1>
          <p>
            Your day, your ideas, and your team.
            <br />
            Together in one thoughtful workspace.
          </p>
          <div className="story-note">
            <Sparkles size={23} />
            <div>
              “I reviewed the Gandhari first cut.”
              <small>
                <Check size={14} /> A moment captured. One less thing to
                remember.
              </small>
            </div>
          </div>
        </div>
        <span className="login-foot">
          Made for the way creative teams work.
        </span>
      </section>
      <section className="login-form">
        <div>
          <span className="eyebrow">YOUR WORKSPACE AWAITS</span>
          <h2>Welcome back.</h2>
          <p>Sign in to make room for what matters.</p>
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              setBusy(true);
              setError("");
              const form = new FormData(e.currentTarget);
              try {
                const result = await signIn("credentials", {
                  email: form.get("email"),
                  password: form.get("password"),
                  redirect: false,
                });
                if (result?.error) setError("Email or password is incorrect.");
                else {
                  router.push("/");
                  router.refresh();
                }
              } catch {
                setError("Unable to sign in. Please try again.");
              } finally {
                setBusy(false);
              }
            }}
          >
            <label>
              Email address
              <input
                name="email"
                type="email"
                autoComplete="username"
                placeholder="you@studio.com"
                required
              />
            </label>
            <label>
              Password
              <input
                name="password"
                type="password"
                autoComplete="current-password"
                placeholder="Your password"
                required
              />
            </label>
            {error && (
              <p role="alert" className="error">
                {error}
              </p>
            )}
            <button className="primary" disabled={busy}>
              {busy ? "Signing in…" : "Sign in"}
            </button>
          </form>
          <p className="muted small">
            Accounts are provisioned by your studio administrator.
          </p>
        </div>
      </section>
    </main>
  );
}
