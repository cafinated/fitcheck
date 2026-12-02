"use client";
import { useState } from "react";
import { supabaseBrowser } from "@/lib/supabase/client";

export default function Login() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function send(e: React.FormEvent) {
    e.preventDefault();
    const { error } = await supabaseBrowser().auth.signInWithOtp({
      email,
      options: { emailRedirectTo: `${window.location.origin}/auth/callback` },
    });
    if (error) setErr(error.message); else setSent(true);
  }
  return (
    <div className="mx-auto mt-24 max-w-sm">
      <h1 className="mb-2 text-2xl font-semibold">Sign in to fitcheck</h1>
      <p className="mb-6 text-sm text-stone-600">Private app. The first account to sign in becomes the owner.</p>
      {sent ? (
        <p className="rounded-lg bg-white p-4 text-sm">Check your email for the sign-in link.</p>
      ) : (
        <form onSubmit={send} className="space-y-3">
          <input className="input" type="email" required placeholder="you@example.com" value={email} onChange={(e) => setEmail(e.target.value)} />
          <button className="btn w-full">Email me a link</button>
          {err && <p className="text-sm text-red-600">{err}</p>}
        </form>
      )}
    </div>
  );
}
