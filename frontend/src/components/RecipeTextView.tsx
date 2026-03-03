 'use client';
import React from 'react';
import RecipeHeader from './RecipeHeader';
import IngredientsSection from './IngredientsSection';
import StepsSection from './StepsSection';
import ChefTip from './ChefTip';

export default function RecipeTextView({ recipe, logoUrl, recipeImageUrl }: { recipe: any; logoUrl: string; recipeImageUrl?: string }) {
  const avatarUrl = recipeImageUrl || logoUrl;
  return (
    <div className="recipe-response">
  <RecipeHeader recipe={recipe} logoUrl={logoUrl} recipeImageUrl={avatarUrl} />
      <IngredientsSection categories={recipe.categories} />
      <hr className="my-4 border-t border-dotted border-white/10" />
      <StepsSection steps={recipe.steps} recipeKey={recipe.recipe_key as string} />
      <ChefTip tip={recipe.tip} />
    </div>
  );
}

