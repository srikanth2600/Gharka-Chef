'use client';

import React from 'react';

export default function AdBanner({ content }: { content: { ad_id?: number; title?: string } }) {
  const title = content?.title ?? 'Sponsored';
  return (
    <div
      className="rounded-lg px-4 py-3 mb-3 flex items-center justify-between border border-white/10"
      style={{ backgroundColor: 'rgba(255,255,255,0.04)' }}
    >
      <span className="text-xs text-white/50 uppercase tracking-wider">{title}</span>
      <span className="text-xs text-white/40">Ad</span>
    </div>
  );
}
