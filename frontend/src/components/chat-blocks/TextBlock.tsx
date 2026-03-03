'use client';

import React from 'react';

export default function TextBlock({ content }: { content: { text?: string } }) {
  const text = content?.text ?? '';
  if (!text) return null;
  return (
    <div className="rounded-xl px-4 py-3 mb-3" style={{ backgroundColor: 'rgba(255,255,255,0.06)' }}>
      <p className="text-sm text-white/90 leading-relaxed">{text}</p>
    </div>
  );
}
