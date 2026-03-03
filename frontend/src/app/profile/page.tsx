'use client';

import { useEffect, useState } from 'react';

export default function ProfilePage() {
  const [name, setName] = useState<string | null>(null);
  const [email, setEmail] = useState<string | null>(null);

  useEffect(() => {
    try {
      setName(localStorage.getItem('gharka_user_name'));
      setEmail(localStorage.getItem('gharka_user_email'));
    } catch {
      setName(null);
      setEmail(null);
    }
  }, []);

  const handleLogout = () => {
    try {
      localStorage.removeItem('gharka_token');
      localStorage.removeItem('gharka_user_email');
      localStorage.removeItem('gharka_user_name');
    } catch {}
    window.location.href = '/';
  };

  return (
    <div className="min-h-screen flex flex-col items-center justify-center bg-[#1a1815] px-4">
      <div className="w-full max-w-xl rounded-2xl border border-white/10 bg-[#2e2a24] p-6 shadow-lg">
        <h1 className="text-2xl font-semibold text-white mb-4">Profile</h1>
        <div className="flex items-center gap-4 mb-6">
          <div className="h-12 w-12 rounded-full bg-orange-500 flex items-center justify-center text-white text-lg font-semibold">
            {(name || email || 'U').trim().charAt(0).toUpperCase()}
          </div>
          <div>
            <div className="text-white font-semibold">{name ?? 'Guest user'}</div>
            <div className="text-sm text-white/70">{email ?? 'No email set'}</div>
          </div>
        </div>

        <div id="upgrade" className="mt-4">
          <h2 className="text-lg font-semibold text-white mb-2">Upgrade</h2>
          <p className="text-sm text-white/70 mb-4">
            Unlock more powerful recipe generation and future Gharka Chef Pro features.
          </p>
          <button className="rounded-xl bg-gradient-to-r from-orange-500 to-red-500 px-4 py-2 text-xs font-semibold uppercase tracking-[0.3em] text-white w-full">
            Upgrade to Pro
          </button>
        </div>

        <div className="mt-6 flex justify-end">
          <button
            type="button"
            onClick={handleLogout}
            className="px-4 py-2 rounded-md border border-red-400 text-red-300 text-sm hover:bg-red-500 hover:text-white transition-colors"
          >
            Logout
          </button>
        </div>
      </div>
    </div>
  );
}

