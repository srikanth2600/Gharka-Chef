'use client';
import React from 'react';
import { usePathname } from 'next/navigation';
import { useSearch } from '@/context/SearchContext';
import { useRouter } from 'next/navigation';

export default function MainLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { recentChats, loadChat, userName, userEmailDisplay } = useSearch();
  const router = useRouter();

  // Home page has its own full layout (sidebar + header + content). Avoid duplicate sidebar and scroll.
  if (pathname === '/' || pathname?.startsWith('/instructions')) {
    return <>{children}</>;
  }

  return (
    <div className="h-screen flex overflow-hidden">
      <aside className="fixed top-16 bottom-0 left-0 z-30 transition-all duration-300 overflow-hidden w-[296px] pr-6" style={{ backgroundColor: '#2e2a24' }}>
        <div className="flex h-full flex-col gap-6 p-4">
          <div className="mt-3 px-2">
            <div className="text-xs font-semibold text-white opacity-80 mb-2">Chats</div>
            <div className="space-y-1">
              {recentChats.length === 0 ? (
                <div className="text-xs text-white opacity-60">No chats yet</div>
              ) : (
                recentChats.slice(0, 20).map((c) => (
                  <button
                    key={c.chat_id}
                    type="button"
                    onClick={async () => {
                      console.log('[Chat] MainLayout loadChat', c.chat_id);
                      await loadChat(c.chat_id);
                      router.push('/');
                    }}
                    className="w-full text-left text-sm text-white truncate px-2 py-1.5 rounded cursor-pointer hover:bg-white/10 border-0"
                  >
                    {c.title}
                  </button>
                ))
              )}
            </div>
          </div>

          <div className="mt-auto">
            <div className="rounded-xl p-4 shadow-md" style={{ backgroundColor: 'rgba(255, 255, 255, 0.1)' }}>
              <button className="w-full rounded-xl bg-gradient-to-r from-orange-500 to-red-500 px-4 py-2 text-xs font-semibold uppercase tracking-[0.3em] text-white">Upgrade</button>
              <div className="mt-3">
                {userName || userEmailDisplay ? (
                  <div className="flex items-center gap-3">
                    <div className="h-10 w-10 rounded-full bg-orange-100 flex items-center justify-center">
                      <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6 text-white" viewBox="0 0 24 24" fill="currentColor">
                        <path d="M12 12a5 5 0 100-10 5 5 0 000 10zm0 2c-4 0-8 2-8 6v2h16v-2c0-4-4-6-8-6z" />
                      </svg>
                    </div>
                    <div>
                      <div className="font-semibold text-white">{userName ?? 'User'}</div>
                      <div className="text-xs text-white opacity-70">{userEmailDisplay ?? ''}</div>
                    </div>
                  </div>
                ) : (
                  <div className="flex items-center gap-3">
                    <div className="h-10 w-10 rounded-full bg-orange-100 flex items-center justify-center">
                      <svg xmlns="http://www.w3.org/2000/svg" className="h-6 w-6 text-white" viewBox="0 0 24 24" fill="currentColor">
                        <path d="M12 12a5 5 0 100-10 5 5 0 000 10zm0 2c-4 0-8 2-8 6v2h16v-2c0-4-4-6-8-6z" />
                      </svg>
                    </div>
                    <div>
                      <div className="font-semibold text-white">Guest</div>
                      <div className="text-xs text-white opacity-70">Not signed in</div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      </aside>

      <div className="flex-1" style={{ marginLeft: 296 }}>
        {/* Header */}
        <header className="fixed top-0 h-16 z-40 flex items-center justify-between px-6 lg:px-10" style={{ left: 296, right: 0, backgroundColor: '#1a1815' }}>
          <div className="flex items-center gap-3">
            <button type="button" onClick={() => router.push('/')} className="inline-flex items-center gap-2 text-white font-semibold" aria-label="Back to chat">
              <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5" viewBox="0 0 20 20" fill="currentColor"><path fillRule="evenodd" d="M9.707 16.707a1 1 0 01-1.414 0l-6-6a1 1 0 010-1.414l6-6a1 1 0 011.414 1.414L5.414 9H17a1 1 0 110 2H5.414l4.293 4.293a1 1 0 010 1.414z" clipRule="evenodd"/></svg>
              Chat
            </button>
          </div>
        </header>

        {/* Content — single scroll container */}
        <main className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden" style={{ paddingTop: 64, paddingBottom: 24 }}>
          {children}
        </main>
      </div>
    </div>
  );
}

