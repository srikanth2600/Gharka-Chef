 'use client';
 import React, { useState } from 'react';
 import { useSearch } from '@/context/SearchContext';
 import { usePathname } from 'next/navigation';

 export default function SearchBarNew(props: {
   value?: string;
   onChange?: (v: any) => void;
   onSubmit?: (text?: string, mode?: 'Text' | 'Video', module?: string) => void;
   loading?: boolean;
   providers?: { id: string; label: string }[];
   selectedProvider?: string | null;
   onProviderChange?: (p: string) => void;
 }) {
  const ctx = useSearch();
  const pathname = usePathname();
  const value = props.value ?? ctx.message ?? '';
  const onChange = props.onChange ?? ctx.setMessage;
  const onSubmit = props.onSubmit ?? ctx.sendMessage;
  const loading = props.loading ?? ctx.loading;
  const providers = props.providers ?? ctx.providers;
  const selectedProvider = props.selectedProvider ?? ctx.selectedProvider;
  const onProviderChange = props.onProviderChange ?? ctx.setSelectedProvider;

  const [isListening, setIsListening] = useState(false);
  const [chatMode, setChatMode] = useState<'Text' | 'Video'>('Text');
  const recognitionRef = React.useRef<any>(null);
  const finalTranscriptRef = React.useRef<string>('');
  const isSubmitAllowed = Boolean((value ?? '').trim()) && !loading;
  const startListening = () => {
    if (typeof window === 'undefined') return;
    const SpeechRecognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    if (!SpeechRecognition) {
      alert('Speech Recognition API not supported in this browser.');
      return;
    }
    try {
      // create only once
      if (!recognitionRef.current) {
        recognitionRef.current = new SpeechRecognition();
        recognitionRef.current.lang = 'en-US';
        recognitionRef.current.interimResults = true;
        recognitionRef.current.maxAlternatives = 1;
        recognitionRef.current.continuous = true; // keep listening across short pauses

        recognitionRef.current.onstart = () => setIsListening(true);
        recognitionRef.current.onend = () => setIsListening(false);
        recognitionRef.current.onerror = (e: any) => {
          // handle common errors gracefully
          console.warn('Speech recognition error', e);
          if (e && e.error === 'no-speech') {
            // user didn't speak — stop listening and keep any previously captured text
            setIsListening(false);
            try {
              recognitionRef.current.stop();
            } catch {}
            return;
          }
          setIsListening(false);
        };
        recognitionRef.current.onnomatch = () => {
          // no match found for the speech — keep listening or stop based on UX
          console.warn('Speech recognition no-match');
        };

        recognitionRef.current.onresult = (event: any) => {
          let interim = '';
          for (let i = event.resultIndex; i < event.results.length; ++i) {
            const transcript = event.results[i][0].transcript;
            if (event.results[i].isFinal) {
              finalTranscriptRef.current += transcript;
            } else {
              interim += transcript;
            }
          }
          const displayText = (finalTranscriptRef.current + ' ' + interim).trim();
          if (displayText) onChange(displayText);
        };
      }
      finalTranscriptRef.current = '';
      recognitionRef.current.start();
    } catch (err) {
      console.warn('Failed to start speech recognition', err);
    }
  };

  const stopListening = () => {
    try {
      if (recognitionRef.current && typeof recognitionRef.current.stop === 'function') {
        recognitionRef.current.stop();
      }
    } catch (e) {
      console.warn('Failed to stop recognition', e);
    } finally {
      setIsListening(false);
    }
  };

  // cleanup on unmount
  React.useEffect(() => {
    return () => {
      try {
        if (recognitionRef.current && typeof recognitionRef.current.stop === 'function') {
          recognitionRef.current.stop();
        }
      } catch {}
    };
  }, []);

   return (
     <div className="w-full max-w-2xl mx-auto px-4 flex justify-center">
       <form
         onSubmit={(e) => {
           e.preventDefault();
           if (isSubmitAllowed) onSubmit(value, chatMode, chatMode === 'Text' ? selectedProvider ?? undefined : undefined);
         }}
         className="w-full"
       >
         <div className="flex flex-col gap-2">
         {/* Main input card with controls inside */}
          <div
            className="rounded-xl px-4 py-2 shadow-lg"
            style={{ background: 'rgba(255,255,255,0.04)' }}
          >
            <textarea
              id="recipe"
              value={value}
              onChange={(e) => onChange(e.target.value)}
              rows={2}
              className="w-full resize-none bg-transparent text-sm outline-none placeholder-white placeholder-opacity-50 text-white"
              placeholder="Ask for a recipe, ingredients, or cooking tips..."
            />

            <div className="mt-3 flex items-center justify-between">
              <div className="flex items-center gap-3">
                {/* Text / Video toggle in chat box */}
                <div className="flex rounded-lg p-0.5 bg-white/10">
                  <button
                    type="button"
                    onClick={() => setChatMode('Text')}
                    className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${chatMode === 'Text' ? 'bg-orange-500 text-white' : 'text-white/80 hover:text-white'}`}
                  >
                    Text
                  </button>
                  <button
                    type="button"
                    onClick={() => setChatMode('Video')}
                    className={`px-3 py-1 text-xs font-medium rounded-md transition-colors ${chatMode === 'Video' ? 'bg-orange-500 text-white' : 'text-white/80 hover:text-white'}`}
                  >
                    Video
                  </button>
                </div>
                {/* LLM dropdown only when Text mode */}
                {chatMode === 'Text' && (!pathname || pathname === '/' || pathname === '/instructions') && providers && providers.length > 0 && (
                  <select
                    value={selectedProvider ?? ''}
                    onChange={(e) => onProviderChange && onProviderChange(e.target.value)}
                    className="ml-2 rounded-full px-3 py-1 text-sm text-white bg-[#2a2a2a] border border-white/10"
                    title="Select model/provider"
                  >
                    {providers.map((p) => (
                      <option key={p.id} value={p.id} className="bg-[#2e2a24] text-white">
                        {p.label}
                      </option>
                    ))}
                  </select>
                )}
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    if (isListening) {
                      stopListening();
                    } else {
                      startListening();
                    }
                  }}
                  title="Voice input"
                  className="text-white text-lg px-2 py-1"
                >
                  {isListening ? '⏺️' : '🎤'}
                </button>
                <button
                  type="submit"
                  disabled={!isSubmitAllowed}
                  aria-disabled={!isSubmitAllowed}
                  className={`ml-2 rounded-full px-4 py-2 text-white text-sm flex items-center justify-center transition-opacity duration-150 ${
                    !isSubmitAllowed ? 'bg-orange-300 opacity-60 cursor-not-allowed' : 'bg-orange-500 hover:bg-orange-600'
                  }`}
                >
                  <span>{loading ? 'Sending...' : 'Send'}</span>
                </button>
              </div>
            </div>
          </div>
         </div>
       </form>
     </div>
   );
 }

