 'use client';
import React from 'react';

function MetaPill({ icon, text }: { icon: string; text: string }) {
  return (
    <span className="meta-pill inline-flex items-center gap-2 text-white text-xs bg-transparent px-1 py-0.5 rounded">
      <span className="text-white text-sm leading-none">{icon}</span>
      <span className="text-white">{text}</span>
    </span>
  );
}

export default function RecipeHeader({ recipe, logoUrl, recipeImageUrl }: { recipe: any; logoUrl: string; recipeImageUrl?: string }) {
  const apiBase = process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8005';
  const [liked, setLiked] = React.useState(false);
  const [bookmarked, setBookmarked] = React.useState(false);
  const avatarUrl = recipeImageUrl || logoUrl;
  React.useEffect(() => {
    if (avatarUrl) {
      console.info('RecipeHeader avatarUrl', avatarUrl);
    }
  }, [avatarUrl]);

  const getToken = () => {
    try { return localStorage.getItem('gharka_token'); } catch { return null; }
  };

  const toggleLike = async () => {
    const token = getToken();
    if (!token) { alert('Please login'); return; }
    try {
      if (!liked) {
        await fetch(`${apiBase}/recipes/${encodeURIComponent(recipe.recipe_key)}/like`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } });
        setLiked(true);
      } else {
        await fetch(`${apiBase}/recipes/${encodeURIComponent(recipe.recipe_key)}/like`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } });
        setLiked(false);
      }
    } catch (e) { console.error(e); }
  };

  const toggleBookmark = async () => {
    const token = getToken();
    if (!token) { alert('Please login'); return; }
    try {
      if (!bookmarked) {
        await fetch(`${apiBase}/recipes/${encodeURIComponent(recipe.recipe_key)}/bookmark`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } });
        setBookmarked(true);
      } else {
        await fetch(`${apiBase}/recipes/${encodeURIComponent(recipe.recipe_key)}/bookmark`, { method: 'DELETE', headers: { Authorization: `Bearer ${token}` } });
        setBookmarked(false);
      }
    } catch (e) { console.error(e); }
  };

  return (
    <div className="recipe-header flex items-start gap-4 mb-4 w-full">
      <div className="bot-avatar flex-shrink-0">
        <img
          src={avatarUrl}
          alt={recipe?.name || 'Recipe'}
          className="h-12 w-12 rounded-lg object-cover"
          loading="lazy"
          onError={(e) => {
            // fallback to logo if image fails to load
            console.error('Failed to load avatar image', avatarUrl);
            try {
              (e.currentTarget as HTMLImageElement).src = logoUrl;
            } catch {}
          }}
        />
      </div>
      <div className="recipe-title-block flex-1">
        <h3 className="text-lg font-semibold text-white text-left">{recipe.name}</h3>
        <div className="recipe-meta flex flex-wrap items-center gap-2 mt-2 text-white">
          <MetaPill icon="👥" text={recipe.servings_display ? String(recipe.servings_display) : recipe.servings ? `${recipe.servings} servings` : 'Servings'} />
          {recipe.time ? <MetaPill icon="⏱" text={recipe.time} /> : null}
          {recipe.difficulty ? <MetaPill icon="📊" text={recipe.difficulty} /> : null}
          {recipe.cuisine ? <MetaPill icon="🌍" text={recipe.cuisine} /> : null}
          <button onClick={toggleLike} className='inline-flex items-center gap-2 px-2 py-1 rounded bg-transparent' style={{color: '#fff'}}>
            <span className="text-sm">{liked ? '♥' : '♡'}</span>
            <span className="text-xs">Like</span>
          </button>
          <button onClick={toggleBookmark} className='inline-flex items-center gap-2 px-2 py-1 rounded bg-transparent' style={{color: '#fff'}}>
            <span className="text-sm">{bookmarked ? '🔖' : '📑'}</span>
            <span className="text-xs">Save</span>
          </button>
        </div>
      </div>
    </div>
  );
}

