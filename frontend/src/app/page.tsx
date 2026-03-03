'use client';

import { useState, useEffect, useRef, type FormEvent, type KeyboardEvent } from 'react';
import { usePathname } from 'next/navigation';
import { useRouter } from 'next/navigation';
import SearchBar from '@/components/SearchBarNew';
import RecipeDisplay from '@/components/RecipeDisplay';
import ChatBlockRenderer from '@/components/chat-blocks/ChatBlockRenderer';
import { getIngredientEmojis } from './ingredientEmojis';

type ChatResponse = {
  title: string;
  servings: number;
  steps: string[];
  ingredients: Array<{
    name: string;
    quantity: string;
    unit: string;
    image_url?: string;
    category?: string;
    emoji?: string;
    nutrition: Record<string, number>;
  }>;
  nutrition_total: Record<string, number>;
  cached: boolean;
};

/** Content block from API */
type ChatBlock = {
  block_type: 'text' | 'recipe' | 'video' | 'ad' | 'cta';
  content_json: Record<string, unknown>;
  display_order?: number;
};

/** UI message: API shape + optional loading/error for optimistic updates */
export type ChatMessage =
  | { role: 'user'; content: string }
  | {
      role: 'assistant';
      recipe?: Record<string, unknown>;
      blocks?: ChatBlock[];
      isLoading?: boolean;
      error?: string;
    };

/** API response: one chat = multiple messages (conversation timeline) */
type ChatApiResponse = {
  chat_id: number;
  messages: Array<
    | { role: 'user'; content: string }
    | { role: 'assistant'; recipe: Record<string, unknown>; blocks?: ChatBlock[] }
  >;
};

/** Convert API recipe object to UI recipe shape for RecipeDisplay */
function recipeApiToUi(recipe: Record<string, unknown> | null, apiBase: string): Record<string, unknown> {
  if (!recipe) return {};
  const r = recipe as Record<string, unknown>;
  const categories: Record<string, unknown[]> = {};
  ((r.ingredients as unknown[]) || []).forEach((ing: unknown) => {
    const i = ing as Record<string, unknown>;
    const cat = (i.category as string) || 'other';
    if (!categories[cat]) categories[cat] = [];
    categories[cat].push({
      name: i.name,
      quantity: i.quantity != null ? String(i.quantity) : '',
      unit: i.unit || '',
      emoji: i.emoji || '',
      image_url: (i.image_url as string)?.startsWith('http') ? (i.image_url as string) : `${apiBase}${i.image_url || ''}`,
      nutrition: (i.nutrition as Record<string, unknown>) || {},
    });
  });
  const recipeImagePath = (r.recipe_image_url as string) || '';
  return {
    name: (r.title as string) || (r.name as string) || 'Recipe',
    servings: (r.servings as number) ?? 2,
    recipe_key: (r.recipe_key as string) || '',
    time: r.time || '',
    difficulty: r.difficulty || '',
    cuisine: r.cuisine || '',
    tip: r.tip || '',
    steps: ((r.steps as unknown[]) || []).map((s: unknown) =>
      typeof s === 'string' ? { title: '', description: s } : s,
    ),
    categories,
    nutrition_total: (r.nutrition_total as Record<string, unknown>) || {},
    cached: (r.cached as boolean) ?? false,
    recipe_image_url: recipeImagePath
      ? (recipeImagePath.startsWith('http') ? recipeImagePath : `${apiBase}${recipeImagePath}`)
      : '',
  };
}

export default function Home() {
  const pathname = usePathname();
  const router = useRouter();
  const [message, setMessage] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<ChatResponse | null>(null);
  const [chatId, setChatId] = useState<number | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const [drawerOpen, setDrawerOpen] = useState(true);
  const [lastMode, setLastMode] = useState<'Text' | 'Image' | 'Video'>('Text');
  const [recentChats, setRecentChats] = useState<{ chat_id: number; title: string }[]>([]);
  const [providers, setProviders] = useState<{ id: string; label: string }[]>([]);
  const [selectedProvider, setSelectedProvider] = useState<string | null>(null);
  const [videos, setVideos] = useState<any[]>([]);
  const [playingVideo, setPlayingVideo] = useState<string | null>(null);
  const [videoReactions, setVideoReactions] = useState<Record<string, { liked: boolean; disliked: boolean }>>({});

  const handleLike = (url: string) => {
    setVideoReactions((prev) => {
      const cur = prev[url] || { liked: false, disliked: false };
      const next = { ...cur, liked: !cur.liked, disliked: cur.liked ? cur.disliked : false };
      return { ...prev, [url]: next };
    });
  };

  const handleDislike = (url: string) => {
    setVideoReactions((prev) => {
      const cur = prev[url] || { liked: false, disliked: false };
      const next = { ...cur, disliked: !cur.disliked, liked: cur.disliked ? cur.liked : false };
      return { ...prev, [url]: next };
    });
  };

  const handleShare = async (url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      // simple feedback
      alert('Video link copied to clipboard');
    } catch {
      // fallback open share dialog
      window.open(url, '_blank');
    }
  };
  // Auth UI / state
  const [showAuth, setShowAuth] = useState(false);
  const [authFullName, setAuthFullName] = useState('');
  const [authEmail, setAuthEmail] = useState('');
  const [authPhone, setAuthPhone] = useState('');
  const [authUserType, setAuthUserType] = useState('Working Professional');
  const [authOtp, setAuthOtp] = useState('');
  const [authLoading, setAuthLoading] = useState(false);
  const [authView, setAuthView] = useState<'login' | 'register' | 'verify'>('login');
  const apiBase = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8005';
  // logged-in user info
  const [userName, setUserName] = useState<string | null>(null);
  const [userEmailDisplay, setUserEmailDisplay] = useState<string | null>(null);
  const [profileMenuOpen, setProfileMenuOpen] = useState(false);

  useEffect(() => {
    try {
      const token = localStorage.getItem('gharka_token');
      if (!token) {
        const name = localStorage.getItem('gharka_user_name');
        const email = localStorage.getItem('gharka_user_email');
        if (name) setUserName(name);
        if (email) setUserEmailDisplay(email);
        return;
      }
      // fetch authoritative user profile
      fetch(`${apiBase}/auth/me`, {
        headers: { Authorization: `Bearer ${token}` },
      })
        .then((res) => {
          if (!res.ok) throw new Error('No profile');
          return res.json();
        })
        .then((json) => {
          if (json?.full_name) {
            setUserName(json.full_name);
            try {
              localStorage.setItem('gharka_user_name', json.full_name);
            } catch {}
          }
          if (json?.email) {
            setUserEmailDisplay(json.email);
            try {
              localStorage.setItem('gharka_user_email', json.email);
            } catch {}
          }
        })
        .catch(() => {
          // fallback to any stored values
          const name = localStorage.getItem('gharka_user_name');
          const email = localStorage.getItem('gharka_user_email');
          if (name) setUserName(name);
          if (email) setUserEmailDisplay(email);
        });
    } catch {
      /* ignore */
    }
  }, []);

  // load user's submitted videos
  useEffect(() => {
    (async () => {
      try {
        const token = localStorage.getItem('gharka_token');
        if (!token) return;
        const res = await fetch(`${apiBase}/user/videos`, { headers: { Authorization: `Bearer ${token}` } });
        if (!res.ok) return;
        const j = await res.json();
        setUserVideos(Array.isArray(j) ? j : []);
      } catch (e) {
        /* ignore */
      }
    })();
  }, [apiBase]);

  // cleanup on mount: ensure URL path is clean
  useEffect(() => {
    try {
      if (typeof window === 'undefined') return;
      if (window.location.pathname === '/video' || window.location.pathname === '/videos') {
        // remove any query params but keep path
        const clean = window.location.pathname;
        window.history.replaceState({}, '', clean);
      }
    } catch {}
  }, []);

  const fetchChats = async () => {
    try {
      const token = localStorage.getItem('gharka_token');
      if (!token) return;
      const res = await fetch(`${apiBase}/chats`, { headers: { Authorization: `Bearer ${token}` } });
      if (!res.ok) return;
      const j = await res.json();
      const chats = Array.isArray(j?.chats) ? j.chats : [];
      setRecentChats(chats);
      console.log('[Chat] fetchChats done', { count: chats.length });
    } catch (e) {
      console.error('[Chat] fetchChats error', e);
    }
  };

  const loadChat = async (id: number) => {
    console.log('[Chat] loadChat called', { chatId: id });
    const token = getToken();
    if (!token) {
      console.warn('[Chat] loadChat: no token, showing auth');
      setShowAuth(true);
      return;
    }
    try {
      const res = await fetch(`${apiBase}/chat/${id}`, { headers: { Authorization: `Bearer ${token}` } });
      if (!res.ok) {
        console.error('[Chat] loadChat failed', res.status);
        return;
      }
      const j = await res.json();
      setChatId(j.chat_id);
      setMessages(j.messages ?? []);
      console.log('[Chat] loadChat done', { chat_id: j.chat_id, messageCount: (j.messages ?? []).length });
    } catch (e) {
      console.error('[Chat] loadChat error', e);
    }
  };

  // fetch available providers from backend
  useEffect(() => {
    (async () => {
      try {
        const res = await fetch(`${apiBase}/providers`);
        if (!res.ok) return;
        const j = await res.json();
        if (Array.isArray(j?.providers)) {
          // backend returns providers as [{id,label}, ...]
          setProviders(j.providers);
          setSelectedProvider(j.default || (j.providers[0] && j.providers[0].id));
        }
      } catch (e) {
        /* ignore */
      }
    })();
  }, [apiBase]);

  // Listen for "findVideo" events dispatched by CTA buttons and perform in-place video lookup
  useEffect(() => {
    const handler = async (ev: any) => {
      try {
        const q = ev?.detail?.query || '';
        if (!q) return;
        const token = getToken();
        const url = `${apiBase}/youtube?title=${encodeURIComponent(q)}&limit=2`;
        const resV = await fetch(url, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
        if (!resV.ok) throw new Error('YouTube lookup failed');
        const jv = await resV.json();
        setVideos(Array.isArray(jv) ? jv.slice(0, 2) : []);
        // scroll to video area
        setPlayingVideo(null);
        // ensure UI scroll to bottom so videos are visible
        setTimeout(() => {
          scrollContainerRef.current?.scrollTo({ top: scrollContainerRef.current.scrollHeight, behavior: 'smooth' });
        }, 100);
      } catch (e) {
        console.error('findVideo handler error', e);
      }
    };
    window.addEventListener('findVideo', handler);
    return () => window.removeEventListener('findVideo', handler);
  }, [apiBase]);

  // load recent chats when logged in (on mount and once after delay in case token loads late)
  useEffect(() => {
    if (getToken()) {
      fetchChats();
    }
    const t = setTimeout(() => {
      if (getToken()) fetchChats();
    }, 500);
    return () => clearTimeout(t);
  }, []);

  // Auto-scroll to bottom when messages change
  useEffect(() => {
    scrollContainerRef.current?.scrollTo({ top: scrollContainerRef.current.scrollHeight, behavior: 'smooth' });
  }, [messages]);

  const getToken = () => {
    try {
      if (typeof window === 'undefined') return null;
      return localStorage.getItem('gharka_token');
    } catch {
      return null;
    }
  };

  const sendMessage = async (text?: string, mode?: 'Text' | 'Image' | 'Video', module?: string) => {
    const token = getToken();
    if (!token) {
      setShowAuth(true);
      return;
    }
    const trimmed = (text ?? message).trim();
    const requestedMode = mode ?? 'Text';
    setLastMode(requestedMode);
    if (!trimmed || loading) return;
    // if caller provided explicit text, mirror it in the input
    if (text) setMessage(text);
    setLoading(true);
    setError(null);
    try {
      // If Video mode, call YouTube lookup endpoint and return videos (no LLM)
      if (requestedMode === 'Video') {
        try {
          const url = `${apiBase}/youtube?title=${encodeURIComponent(trimmed)}&limit=2`;
          const resV = await fetch(url, { headers: { Authorization: `Bearer ${token}` } });
          if (!resV.ok) {
            throw new Error(`YouTube lookup failed ${resV.status}`);
          }
          const jv = await resV.json();
          setVideos(Array.isArray(jv) ? jv.slice(0, 2) : []);
          setData(null);
          setLoading(false);
          return;
        } catch (vy) {
          console.error('YouTube lookup failed', vy);
          throw vy;
        }
      }
      // Optimistic UI: show user message + loading assistant immediately
      setMessages((prev) => [
        ...prev,
        { role: 'user', content: trimmed },
        { role: 'assistant', isLoading: true },
      ]);

      const moduleQuery = module ?? selectedProvider;
      const includeVideosFlag = false; // only enabled via explicit UI toggle in future
      console.info('Sending chat request', { url: `${apiBase}/chat`, chat_id: chatId, message: trimmed, module: moduleQuery, include_videos: includeVideosFlag });
      const url = `${apiBase}/chat${moduleQuery ? `?module=${encodeURIComponent(moduleQuery)}` : ''}`;
      const res = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body: JSON.stringify({ chat_id: chatId ?? null, message: trimmed, include_videos: includeVideosFlag }),
      });
      console.info('Chat response status', res.status);
      if (!res.ok) {
        if (res.status === 401) {
          localStorage.removeItem('gharka_token');
          setShowAuth(true);
          throw new Error('Authentication required');
        }
        throw new Error(`Request failed ${res.status}`);
      }
      const isLLM = res.headers.get('x-llm-generation') === 'true';
      let json: ChatApiResponse;
      if (isLLM) {
        let timeoutId: ReturnType<typeof setTimeout>;
        json = await Promise.race([
          res.json().then((j: ChatApiResponse) => {
            clearTimeout(timeoutId);
            return j;
          }),
          new Promise<ChatApiResponse>((_, rej) => {
            timeoutId = setTimeout(
              () => rej(new Error('Request timed out while generating recipe. Try again in a few seconds.')),
              60000,
            );
          }),
        ]);
      } else {
        json = (await res.json()) as ChatApiResponse;
      }
      console.info('Chat response json', json);
      setChatId(json.chat_id);
      // Replace optimistic messages with real API response
      setMessages(json.messages);
      const lastMsg = json.messages[json.messages.length - 1];
      const lastRecipe = lastMsg && lastMsg.role === 'assistant' ? lastMsg.recipe : null;
      const uiRecipe = recipeApiToUi(lastRecipe, apiBase) as Record<string, unknown>;
      setData(Object.keys(uiRecipe).length ? (uiRecipe as ChatResponse) : null);
      if (requestedMode === 'Image') {
        console.info('Image mode requested — render poster view when ready');
      }
      try {
        fetchChats();
      } catch {}
    } catch (err) {
      const errMessage = err instanceof Error ? err.message : 'Unknown error';
      setError(errMessage);
      // Replace loading placeholder with assistant error message
      setMessages((prev) => {
        const next = [...prev];
        const last = next[next.length - 1];
        if (last && last.role === 'assistant' && 'isLoading' in last && last.isLoading) {
          next[next.length - 1] = { ...last, isLoading: false, error: errMessage };
          return next;
        }
        return prev;
      });
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    await sendMessage();
  };

  const handleKeyDown = async (e: KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      await sendMessage();
    }
  };

  // Auth flows
  const requestOtp = async () => {
    if (!authEmail) return;
    setAuthLoading(true);
    try {
      const res = await fetch(`${apiBase}/auth/request-otp`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: authEmail }),
      });
      // If dev flag returns otp include it in console for dev debugging
      if (res.ok && res.headers.get('content-type')?.includes('application/json')) {
        const j = await res.json();
        if (j?.otp) console.info('DEV OTP:', j.otp);
      }
    } catch (e) {
      console.error(e);
    } finally {
      setAuthLoading(false);
    }
  };

  const registerUser = async () => {
    if (!authEmail || !authFullName || !authUserType) return;
    setAuthLoading(true);
    try {
      const res = await fetch(`${apiBase}/auth/register`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          full_name: authFullName,
          email: authEmail,
          phone: authPhone || null,
          user_type: authUserType,
        }),
      });
      if (res.ok && res.headers.get('content-type')?.includes('application/json')) {
        const j = await res.json();
        if (j?.otp) console.info('DEV OTP:', j.otp);
      }
    } catch (e) {
      console.error(e);
    } finally {
      setAuthLoading(false);
    }
  };

  const verifyOtp = async () => {
    if (!authEmail || !authOtp) return;
    setAuthLoading(true);
    try {
      const res = await fetch(`${apiBase}/auth/verify-otp`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: authEmail, code: authOtp }),
      });
      if (!res.ok) {
        throw new Error(`Verify failed ${res.status}`);
      }
      const json = await res.json();
      if (json?.token) {
        localStorage.setItem('gharka_token', json.token);
        // persist user info locally for UI
        if (authEmail) {
          localStorage.setItem('gharka_user_email', authEmail);
          setUserEmailDisplay(authEmail);
        }
        if (authFullName) {
          localStorage.setItem('gharka_user_name', authFullName);
          setUserName(authFullName);
        }
        setShowAuth(false);
        // retry sending message if one was pending
        if (message.trim()) {
          await sendMessage();
        }
      }
    } catch (e) {
      console.error(e);
    } finally {
      setAuthLoading(false);
    }
  };

  const getImageUrl = (url?: string) => {
    if (!url) return null;
    return url.startsWith('http') ? url : `${apiBase}${url}`;
  };

  const getIngredientDisplay = (ingredient: ChatResponse['ingredients'][0]) => {
    // Use emoji from API if available, otherwise calculate from name
    if (ingredient.emoji && ingredient.category) {
      return {
        categoryEmoji: ingredient.category,
        ingredientEmoji: ingredient.emoji,
      };
    }
    // Fallback to client-side emoji mapping - normalize keys to categoryEmoji/ingredientEmoji
    const { category, ingredient: ingredientEmoji } = getIngredientEmojis(ingredient.name);
    return { categoryEmoji: category, ingredientEmoji };
  };

  const handleLogout = () => {
    try {
      localStorage.removeItem('gharka_token');
      localStorage.removeItem('gharka_user_email');
      localStorage.removeItem('gharka_user_name');
    } catch {}
    setUserName(null);
    setUserEmailDisplay(null);
    setProfileMenuOpen(false);
  };

  return (
    <div className="h-screen flex flex-col overflow-hidden" style={{ backgroundColor: '#1a1815' }}>
      {/* fixed left sidebar header */}
      <header
        className="fixed top-0 h-16 z-40 flex items-center justify-center"
        style={{
          left: '0',
          width: drawerOpen ? '296px' : '70px',
          backgroundColor: '#2e2a24',
          paddingLeft: '16px',
          paddingRight: drawerOpen ? '24px' : '8px',
        }}
      >
        <div className="flex items-center gap-3 w-full justify-center">
          <img src="/logo.png" alt="logo" className="h-12 w-12 object-contain" />
          {drawerOpen && <h3 className="text-lg font-bold text-white">GharKa Chef</h3>}
        </div>
      </header>

      {/* fixed right side header */}
      <header
        className="fixed top-0 h-16 z-40 flex items-center justify-between px-6 lg:px-10"
        style={{
          left: drawerOpen ? '296px' : '70px',
          right: 0,
          backgroundColor: '#1a1815',
        }}
      >
        <button
          type="button"
          onClick={() => setDrawerOpen((s) => !s)}
          className="inline-flex h-8 w-8 items-center justify-center rounded-md hover:bg-white hover:bg-opacity-10 transition-colors"
          aria-label="Toggle sidebar"
        >
          <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5 text-white" viewBox="0 0 20 20" fill="currentColor">
            <path
              fillRule="evenodd"
              d="M3 5a1 1 0 011-1h12a1 1 0 110 2H4a1 1 0 01-1-1zM3 10a1 1 0 011-1h12a1 1 0 110 2H4a1 1 0 01-1-1zM3 15a1 1 0 011-1h12a1 1 0 110 2H4a1 1 0 01-1-1z"
              clipRule="evenodd"
            />
          </svg>
        </button>
        <div className="relative flex items-center gap-3">
          <button
            type="button"
            onClick={() => {
              console.log('[Chat] New chat clicked');
              setChatId(null);
              setMessages([]);
              setData(null);
            }}
            className="text-sm text-white opacity-80 hover:opacity-100 px-3 py-1.5 rounded-lg hover:bg-white/10 transition-colors cursor-pointer"
          >
            New chat
          </button>
          {userName && (
            <span className="hidden sm:inline text-sm text-white opacity-80 max-w-[160px] truncate">
              {userName}
            </span>
          )}
          <button
            type="button"
            aria-label="User menu"
            onClick={() => setProfileMenuOpen((open) => !open)}
            className="h-9 w-9 rounded-full bg-orange-500 flex items-center justify-center text-white font-semibold hover:bg-orange-400 transition-colors"
          >
            {(userName || userEmailDisplay || 'U')
              .trim()
              .charAt(0)
              .toUpperCase()}
          </button>
          {profileMenuOpen && (
            <div className="absolute right-0 top-11 w-44 rounded-md bg-[#2e2a24] border border-white/10 shadow-lg z-50">
              <button
                type="button"
                className="w-full text-left px-3 py-2 text-sm text-white hover:bg-white/10"
                onClick={() => {
                  setProfileMenuOpen(false);
                  router.push('/profile');
                }}
              >
                Profile
              </button>
              <button
                type="button"
                className="w-full text-left px-3 py-2 text-sm text-white hover:bg-white/10"
                onClick={() => {
                  setProfileMenuOpen(false);
                  router.push('/profile#upgrade');
                }}
              >
                Upgrade
              </button>
              <button
                type="button"
                className="w-full text-left px-3 py-2 text-sm text-red-300 hover:bg-red-500 hover:text-white"
                onClick={handleLogout}
              >
                Logout
              </button>
            </div>
          )}
        </div>
      </header>

      {/* fixed left sidebar - ensure clickable */}
      <aside
        className={`fixed top-16 bottom-0 left-0 z-30 transition-all duration-300 overflow-hidden ${
          drawerOpen ? 'w-[296px] pr-6' : 'w-[70px] pr-2'
        }`}
        style={{ backgroundColor: '#2e2a24', pointerEvents: 'auto' }}
      >
        <div className="flex h-full flex-col gap-6 p-4">
          <div className={`flex items-center gap-2 ${drawerOpen ? 'justify-start' : 'justify-center'} flex-wrap`}>
            <button
              aria-label="Facebook"
              className="flex items-center justify-center w-10 h-10 rounded-lg hover:bg-white hover:bg-opacity-10 transition-colors"
              style={{ backgroundColor: 'rgba(59, 130, 246, 0.1)' }}
            >
              <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5 text-blue-400" viewBox="0 0 24 24" fill="currentColor">
                <path d="M22 12a10 10 0 10-11.5 9.9v-7h-2.2v-2.9h2.2V9.3c0-2.2 1.3-3.4 3.3-3.4.96 0 1.97.17 1.97.17v2.2h-1.12c-1.1 0-1.45.69-1.45 1.4v1.68h2.47l-.4 2.9h-2.07v7A10 10 0 0022 12z" />
              </svg>
            </button>
            <button
              aria-label="Instagram"
              className="flex items-center justify-center w-10 h-10 rounded-lg hover:bg-white hover:bg-opacity-10 transition-colors"
              style={{ backgroundColor: 'rgba(236, 72, 153, 0.1)' }}
            >
              <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5 text-pink-400" viewBox="0 0 24 24" fill="currentColor">
                <path d="M7 2h10a5 5 0 015 5v10a5 5 0 01-5 5H7a5 5 0 01-5-5V7a5 5 0 015-5zm5 6.2A4.8 4.8 0 1016.8 13 4.8 4.8 0 0012 8.2zm6.4-2.6a1.2 1.2 0 11-1.2-1.2 1.2 1.2 0 011.2 1.2z" />
              </svg>
            </button>
            <button
              aria-label="WhatsApp"
              className="flex items-center justify-center w-10 h-10 rounded-lg hover:bg-white hover:bg-opacity-10 transition-colors"
              style={{ backgroundColor: 'rgba(34, 197, 94, 0.1)' }}
            >
              <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5 text-green-400" viewBox="0 0 24 24" fill="currentColor">
                <path d="M20.5 3.5A11 11 0 1012 23a10.6 10.6 0 008.1-3.5L23 21l-1.5-3.5A10.6 10.6 0 0024 12 11 11 0 0020.5 3.5zM12 20a8 8 0 01-4.2-1.2l-.3-.2-3 1 1-3-.2-.3A8 8 0 1120 12a8 8 0 01-8 8z" />
              </svg>
            </button>
          </div>

          <div className="border-t" style={{ borderColor: 'rgba(255, 255, 255, 0.1)' }} />

          <div className="mt-3 px-2 overflow-y-auto flex-1 min-h-0">
            <div className="text-xs font-semibold text-white opacity-80 mb-2">Chats</div>
            <div className="space-y-1">
              {recentChats.length === 0 ? (
                <div className="text-xs text-white opacity-60">No chats yet</div>
              ) : (
                recentChats.slice(0, 20).map((c) => (
                  <button
                    key={c.chat_id}
                    type="button"
                    onClick={() => loadChat(c.chat_id)}
                    className="w-full text-left text-sm text-white truncate px-2 py-1.5 rounded cursor-pointer hover:bg-white/10 focus:bg-white/15 active:bg-white/20 outline-none border-0"
                  >
                    {c.title}
                  </button>
                ))
              )}
            </div>
          </div>

          <div className="mt-auto">
            <div className="rounded-xl p-4 shadow-md" style={{ backgroundColor: 'rgba(255, 255, 255, 0.1)' }}>
              <button className="w-full rounded-xl bg-gradient-to-r from-orange-500 to-red-500 px-4 py-2 text-xs font-semibold uppercase tracking-[0.3em] text-white">
                Upgrade
              </button>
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

      {/* main scrollable content between fixed header (64px) and search bar (96px) */}
      <main
        className="fixed flex flex-col inset-x-0"
        style={{
          top: 64, // header height
          bottom: 96, // reserved for search bar area
          left: drawerOpen ? 296 : 70,
          right: 0,
          backgroundColor: '#1a1815',
          zIndex: 0,
        }}
      >
        <div ref={scrollContainerRef} className="flex-1 min-h-0 overflow-y-auto overflow-x-hidden w-full flex justify-center">
          <div className="w-full max-w-2xl px-4 py-6 pb-12 text-center min-h-full">
            {messages.length === 0 && !playingVideo && videos.length === 0 && (!pathname || pathname === '/' || pathname.startsWith('/instructions')) && (
              <>
                <img src="/logo.png" alt="logo" className="h-24 w-24 object-contain mb-6 mx-auto block" />
                <h1 className="text-3xl font-bold mb-2 text-white">
                  Welcome to Ghar Ka Chef! <span>🍳</span>
                </h1>
                <p className="text-sm text-white opacity-70 mb-8">
                  Your AI-powered kitchen companion for delicious recipes, ingredients, and nutrition insights.
                </p>
              </>
            )}

            {/* Conversation timeline: user bubbles + assistant blocks (text, recipe, video, ad, cta) */}
            {messages.length > 0 && (
              <div className="space-y-6 text-left">
                {messages.map((msg, idx) =>
                  msg.role === 'user' ? (
                    <div key={idx} className="flex justify-end">
                      <div className="rounded-2xl px-4 py-2 max-w-[85%]" style={{ backgroundColor: 'rgba(249, 115, 22, 0.2)' }}>
                        <p className="text-sm text-white">{msg.content}</p>
                      </div>
                    </div>
                  ) : (
                    <div key={idx} className="w-full flex justify-center">
                      <div className="w-full max-w-2xl">
                        {msg.isLoading ? (
                          <div className="rounded-xl px-4 py-4 flex items-center gap-2" style={{ backgroundColor: 'rgba(255,255,255,0.06)' }}>
                            <span className="flex gap-1">
                              <span className="w-2 h-2 rounded-full bg-white/60 animate-bounce" style={{ animationDelay: '0ms' }} />
                              <span className="w-2 h-2 rounded-full bg-white/60 animate-bounce" style={{ animationDelay: '150ms' }} />
                              <span className="w-2 h-2 rounded-full bg-white/60 animate-bounce" style={{ animationDelay: '300ms' }} />
                            </span>
                            <span className="text-sm text-white/70">Thinking...</span>
                          </div>
                        ) : msg.error ? (
                          <div className="rounded-xl px-4 py-3 border border-red-500/50 bg-red-500/10">
                            <p className="text-sm text-red-300">{msg.error}</p>
                          </div>
                        ) : msg.blocks && msg.blocks.length > 0 ? (
                          msg.blocks.map((block, bidx) => (
                            <ChatBlockRenderer
                              key={bidx}
                              block={block}
                              recipe={msg.recipe ?? undefined}
                            />
                          ))
                        ) : (
                          <RecipeDisplay
                            recipe={recipeApiToUi(msg.recipe ?? {}, apiBase) as any}
                            mode="text"
                            logoUrl="/logo.png"
                            recipeImageUrl={String((recipeApiToUi(msg.recipe ?? {}, apiBase) as any).recipe_image_url || '')}
                          />
                        )}
                      </div>
                    </div>
                  ),
                )}
                <div ref={messagesEndRef} />
              </div>
            )}
            {videos && videos.length > 0 && (
              <div className="mt-4 w-full flex justify-center">
                <div className="w-full max-w-2xl grid grid-cols-1 sm:grid-cols-2 gap-4">
                  {videos.slice(0, 2).map((v: any, i: number) => {
                    const watchUrl: string = v.watchUrl || v.url || '';
                    // extract video id
                    const m = watchUrl.match(/[?&]v=([^&]+)/);
                    const vid = m ? m[1] : (watchUrl.split('/').pop() || '');
                    const isPlaying = playingVideo === watchUrl;
                    return (
                      <div key={i} className="bg-[#2e2a24] p-3 rounded flex flex-col items-center">
                        {!isPlaying ? (
                          <div className="w-full flex flex-col gap-2 items-center">
                            <button
                              onClick={() => {
                                // play video within main layout; keep other videos visible
                                setPlayingVideo(watchUrl);
                              }}
                              className="w-full flex items-center justify-center relative"
                              aria-label={`Play ${v.title}`}
                            >
                              {v.thumbnail && (
                                <div style={{ position: 'relative' }}>
                                  <img
                                    src={v.thumbnail}
                                    alt={v.title}
                                    className="object-cover rounded"
                                    style={{
                                      width: Math.round(300 * 0.6),
                                      height: Math.round(300 * (16 / 9) * 0.3),
                                    }}
                                  />
                                  <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', pointerEvents: 'none' }}>
                                    <div style={{ background: 'rgba(0,0,0,0.5)', borderRadius: '50%', padding: 8 }}>
                                      <svg width="20" height="20" viewBox="0 0 24 24" fill="white" xmlns="http://www.w3.org/2000/svg">
                                        <path d="M8 5v14l11-7z" />
                                      </svg>
                                    </div>
                                  </div>
                                </div>
                              )}
                            </button>
                            <div className="w-full flex items-center justify-between">
                              <div className="text-left w-full">
                                <div className="text-sm font-semibold text-white">{v.title}</div>
                                <div className="text-xs text-white opacity-70">{v.channel || v.author || ''}</div>
                              </div>
                            </div>
                          </div>
                        ) : (
                          <div className="w-full flex flex-col items-center">
                            <div style={{ width: Math.round(300 * 0.6) }}>
                              <div
                                style={{
                                  position: 'relative',
                                  paddingTop: `${(Math.round(300 * (16 / 9) * 0.3) / Math.round(300 * 0.6)) * 100}%`,
                                }}
                              >
                                <iframe
                                  src={`https://www.youtube.com/embed/${vid}?autoplay=1`}
                                  title={v.title}
                                  allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                                  allowFullScreen
                                  style={{ position: 'absolute', top: 0, left: 0, width: '100%', height: '100%', borderRadius: 8 }}
                                />
                              </div>
                            </div>
                            <div className="mt-2 w-full flex flex-col items-center gap-2">
                              <div className="w-full flex justify-between items-center">
                                <div className="text-sm text-white max-w-xs truncate">{v.title}</div>
                                <div className="flex items-center gap-3">
                                  <button className={`text-sm ${videoReactions[watchUrl]?.liked ? 'text-green-400' : 'text-white'}`} onClick={() => handleLike(watchUrl)}>
                                    👍
                                  </button>
                                  <button className={`text-sm ${videoReactions[watchUrl]?.disliked ? 'text-red-400' : 'text-white'}`} onClick={() => handleDislike(watchUrl)}>
                                    👎
                                  </button>
                                  <button className="text-xs text-white underline" onClick={() => setPlayingVideo(null)}>
                                    Close
                                  </button>
                                </div>
                              </div>
                              <div className="w-full flex items-center justify-end gap-2">
                                <button
                                  onClick={() => handleShare(watchUrl)}
                                  className="text-xs px-2 py-1 rounded bg-orange-500 text-white"
                                >
                                  Share
                                </button>
                              </div>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        </div>
      </main>

      {/* Fixed bottom centered search bar */}
      <div
        className="fixed left-0 right-0 backdrop-blur-md"
        style={{
          backgroundColor: 'rgba(26,24,21,0.85)',
          bottom: '2.75rem',
          left: drawerOpen ? '296px' : '70px',
          right: 0,
          zIndex: 60,
        }}
      >
        <div className="max-w-2xl w-full mx-auto px-4">
          <SearchBar
            value={message}
            onChange={setMessage}
            onSubmit={sendMessage}
            loading={loading}
            providers={providers}
            selectedProvider={selectedProvider}
            onProviderChange={setSelectedProvider}
          />
        </div>
      </div>

      {/* Safety note just below fixed search box */}
      <div
        className="fixed z-50 left-0 right-0 flex justify-center pointer-events-none"
        style={{ bottom: '0.75rem', left: drawerOpen ? '296px' : '70px', right: 0 }}
      >
        <div className="max-w-2xl w-full px-4">
          <p className="text-center text-xs text-white opacity-60">
            Gharka Chef can make mistakes. Check important food safety information
          </p>
        </div>
      </div>

      {/* Auth modal with separate screens: Login, Register, Verify */}
      {showAuth && (
        <div className="fixed inset-0 z-70 flex items-center justify-center bg-black bg-opacity-50">
          <div className="w-full max-w-md rounded-lg p-6" style={{ background: '#2e2a24' }}>
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-white">Authentication</h3>
              <div className="text-sm">
                <button
                  className={`px-3 py-1 mr-2 rounded ${
                    authView === 'login' ? 'bg-white text-black' : 'bg-transparent text-white'
                  }`}
                  onClick={() => setAuthView('login')}
                >
                  Login
                </button>
                <button
                  className={`px-3 py-1 rounded ${
                    authView === 'register' ? 'bg-white text-black' : 'bg-transparent text-white'
                  }`}
                  onClick={() => setAuthView('register')}
                >
                  Register
                </button>
              </div>
            </div>

            {authView === 'login' && (
              <>
                <p className="text-sm text-white opacity-80 mb-3">Enter your Email and Phone to receive an OTP.</p>
                <div className="space-y-2 mb-3">
                  <input
                    required
                    className="w-full px-3 py-2 rounded bg-[#2e2a24] border border-white border-opacity-20 text-white"
                    placeholder="Email"
                    value={authEmail}
                    onChange={(e) => setAuthEmail(e.target.value)}
                  />
                  <input
                    required
                    className="w-full px-3 py-2 rounded bg-[#2e2a24] border border-white border-opacity-20 text-white"
                    placeholder="Phone (with country code)"
                    value={authPhone}
                    onChange={(e) => setAuthPhone(e.target.value)}
                  />
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    className="rounded px-3 py-2 bg-transparent border border-white border-opacity-20 text-white"
                    onClick={() => setShowAuth(false)}
                  >
                    Cancel
                  </button>
                  <button
                    className="rounded px-3 py-2 bg-orange-500 text-white"
                    onClick={async () => {
                      await requestOtp();
                      setAuthView('verify');
                    }}
                    disabled={authLoading || !authEmail || !authPhone}
                  >
                    Request OTP
                  </button>
                </div>
              </>
            )}

            {authView === 'register' && (
              <>
                <p className="text-sm text-white opacity-80 mb-3">
                  All fields are required. Email is primary (OTP will be sent to email when available).
                </p>
                <div className="space-y-2 mb-3">
                  <input
                    required
                    className="w-full px-3 py-2 rounded bg-[#2e2a24] border border-white border-opacity-20 text-white"
                    placeholder="Full name"
                    value={authFullName}
                    onChange={(e) => setAuthFullName(e.target.value)}
                  />
                  <input
                    required
                    className="w-full px-3 py-2 rounded bg-[#2e2a24] border border-white border-opacity-20 text-white"
                    placeholder="Email"
                    value={authEmail}
                    onChange={(e) => setAuthEmail(e.target.value)}
                  />
                  <input
                    required
                    className="w-full px-3 py-2 rounded bg-[#2e2a24] border border-white border-opacity-20 text-white"
                    placeholder="Phone (with country code)"
                    value={authPhone}
                    onChange={(e) => setAuthPhone(e.target.value)}
                  />
                  <select
                    required
                    className="w-full px-3 py-2 rounded bg-[#2e2a24] border border-white border-opacity-20 text-white"
                    value={authUserType}
                    onChange={(e) => setAuthUserType(e.target.value)}
                  >
                    <option className="bg-[#2e2a24] text-white">Working Professional</option>
                    <option className="bg-[#2e2a24] text-white">House Wife</option>
                    <option className="bg-[#2e2a24] text-white">Freelance</option>
                    <option className="bg-[#2e2a24] text-white">Student</option>
                    <option className="bg-[#2e2a24] text-white">Business</option>
                    <option className="bg-[#2e2a24] text-white">Other</option>
                  </select>
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    className="rounded px-3 py-2 bg-transparent border border-white border-opacity-20 text-white"
                    onClick={() => setShowAuth(false)}
                  >
                    Cancel
                  </button>
                  <button
                    className="rounded px-3 py-2 bg-orange-500 text-white"
                    onClick={async () => {
                      await registerUser();
                      setAuthView('verify');
                    }}
                    disabled={authLoading || !authFullName || !authEmail}
                  >
                    Register &amp; Send OTP
                  </button>
                </div>
              </>
            )}

            {authView === 'verify' && (
              <>
                <p className="text-sm text-white opacity-80 mb-3">Enter the 6-digit OTP you received.</p>
                <div className="space-y-2 mb-3">
                  <input
                    required
                    className="w-full px-3 py-2 rounded bg-[#2e2a24] border border-white border-opacity-20 text-white"
                    placeholder="Email (used for OTP)"
                    value={authEmail}
                    onChange={(e) => setAuthEmail(e.target.value)}
                  />
                  <input
                    required
                    className="w-full px-3 py-2 rounded bg-[#2e2a24] border border-white border-opacity-20 text-white"
                    placeholder="OTP"
                    value={authOtp}
                    onChange={(e) => setAuthOtp(e.target.value)}
                  />
                </div>
                <div className="flex justify-between items-center">
                  <button
                    className="text-sm text-white underline"
                    onClick={() => {
                      setAuthView('login');
                    }}
                  >
                    Back
                  </button>
                  <div className="flex gap-2">
                    <button
                      className="rounded px-3 py-2 bg-transparent border border-white border-opacity-20 text-white"
                      onClick={() => setShowAuth(false)}
                    >
                      Cancel
                    </button>
                    <button
                      className="rounded px-3 py-2 bg-green-600 text-white"
                      onClick={verifyOtp}
                      disabled={authLoading || !authEmail || !authOtp}
                    >
                      Verify OTP
                    </button>
                  </div>
                </div>
              </>
            )}
          </div>
        </div>
      )}
      <style jsx global>{`
        body {
          font-family: 'Inter', 'SF Pro Display', system-ui, -apple-system, sans-serif;
        }
      `}</style>
    </div>
  );
}

