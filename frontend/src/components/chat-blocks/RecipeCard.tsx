'use client';

import React from 'react';
import RecipeDisplay from '@/components/RecipeDisplay';

const apiBase = typeof window !== 'undefined' ? (process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8005') : '';

/** Convert API recipe object to UI shape for RecipeDisplay */
function recipeToUi(recipe: Record<string, unknown> | null): Record<string, unknown> {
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
  const servingsRaw = (r.servings_raw as string) || (r.servings as unknown ? String(r.servings) : '');
  const servingsDisplay = servingsRaw ? (servingsRaw) : 'Servings';
  return {
    name: (r.title as string) || (r.name as string) || 'Recipe',
    servings: (r.servings as number) ?? 2,
    servings_display: servingsDisplay,
    recipe_key: (r.recipe_key as string) || '',
    steps: ((r.steps as unknown[]) || []).map((s: unknown) =>
      typeof s === 'string' ? { title: '', description: s } : s,
    ),
    categories,
    nutrition_total: (r.nutrition_total as Record<string, unknown>) || {},
    recipe_image_url: recipeImagePath.startsWith('http') ? recipeImagePath : `${apiBase}${recipeImagePath}`,
  };
}

export default function RecipeCard({
  content,
  recipe,
}: {
  content: { recipe_id?: number };
  recipe: Record<string, unknown> | null;
}) {
  const uiRecipe = recipeToUi(recipe);
  if (!Object.keys(uiRecipe).length) return null;
  return (
    <div className="mb-4">
      <RecipeDisplay
        recipe={uiRecipe as any}
        mode="text"
        logoUrl="/logo.png"
        recipeImageUrl={String(uiRecipe.recipe_image_url || '')}
      />
    </div>
  );
}
