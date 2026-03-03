'use client';

import React from 'react';
import Link from 'next/link';

export default function ActionButton({
  content,
  recipe,
}: {
  content: { label?: string; url?: string };
  recipe?: Record<string, unknown> | undefined;
}) {
  // Default label changed to "Find a chef"
  const label = content?.label ?? 'Find a chef';
  const url = content?.url ?? '/find-chef';
  const recipeTitle = (recipe && (recipe.title || recipe.name)) || '';
  const videoSearchUrl = `/videos?query=${encodeURIComponent(String(recipeTitle || ''))}`;

  return (
    <div className="mb-6 flex items-center gap-3 justify-center" style={{ zIndex: 10 }}>
      <Link
        href={url}
        className="inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-medium text-white bg-gradient-to-r from-orange-500 to-red-500 hover:from-orange-600 hover:to-red-600 transition-colors"
      >
        {label}
        <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 5l7 7-7 7" />
        </svg>
      </Link>
      <Link
        href={videoSearchUrl}
        className="inline-flex items-center gap-2 rounded-xl px-3 py-2 text-sm font-medium text-white bg-gray-700 hover:bg-gray-600 transition-colors"
      >
        {/* Use a button to perform in-place video lookup (dispatch event) instead of navigating */}
        <button
          type="button"
          onClick={(e) => {
            e.preventDefault();
            try {
              window.dispatchEvent(new CustomEvent('findVideo', { detail: { query: String(recipeTitle || '') } }));
            } catch (err) {
              // fallback to navigation if dispatch fails
              window.location.href = videoSearchUrl;
            }
          }}
          className="inline-flex items-center gap-2"
          aria-label="Find video for recipe"
        >
          Find Video
          <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 10l4 2-4 2V10zM4 6v12h6" />
          </svg>
        </button>
      </Link>
    </div>
  );
}
