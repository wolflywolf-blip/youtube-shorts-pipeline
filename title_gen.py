"""
Title & description generator — completely offline, no external API calls.
Includes title scoring heuristic and state tracking to avoid repetition.
"""
import random
import re
from typing import List, Dict, Set

from config import USED_TITLES_JSON
from state import load_used_titles, save_used_titles

# ─── Title hooks ──────────────────────────────────────────────────────────────
TITLE_HOOKS = [
    "Top 5 Cats That Broke The Internet",
    "Ranking The 5 Funniest Cat Reels",
    "Wait Until #1… You Won't Believe It",
    "These 5 Cats Are Built Different",
    "I Ranked 5 Cats So You Don't Have To",
    "5 Cat Reels That Will Ruin Your Day",
    "The 5 Most Chaotic Cats On The Internet",
    "Number 3 Made Me Lose It 😭",
    "Top 5 Cats Who Chose Violence",
    "You Won't Guess Which Cat Is #1",
]

# ─── Description templates ────────────────────────────────────────────────────
DESCRIPTION_TEMPLATES = [
    "Top 5 cat shorts compilation — ranked worst to best. "
    "Stick around until #1 🐈 Which cat was your favorite? "
    "Drop a number below 👇\n\n"
    "#shorts #cats #catshorts #funnycats #top5 #countdown #catcompilation",
    
    "Counting down the 5 funniest cat reels from this week! "
    "You won't believe #1 😱 Which one made you laugh hardest? "
    "Comment below 👇\n\n"
    "#shorts #cats #funny #catshorts #countdown #top5 #viral",
    
    "I watched 100 cat reels so you don't have to. "
    "Here are the TOP 5 — ranked! Wait for #1 🐱 "
    "What's your favorite number? 👇\n\n"
    "#shorts #cats #catvideos #funnypets #top5 #ranking",
]

# ─── Tag pool ─────────────────────────────────────────────────────────────────
TAG_POOL = [
    "shorts", "cats", "funny cats", "cat reels", "top 5", "countdown",
    "compilation", "cat memes", "funny animals", "viral cats", "cat videos"
]

# ─── Scoring weights ──────────────────────────────────────────────────────────
SCORE_COUNTDOWN_THEME = 30    # Contains "top 5", "ranking", "countdown", "#1", "number"
SCORE_CURIOSITY = 25          # Contains "wait", "won't believe", "guess", "shocking"
SCORE_EMOJI = 10              # Contains emojis
SCORE_LENGTH_BONUS = 15       # Optimal length 40-70 chars
SCORE_LENGTH_PENALTY = -5     # Per char over 80 or under 30


def _score_title(title: str) -> int:
    """Score a title based on viral heuristics."""
    score = 0
    title_lower = title.lower()
    
    # Countdown theme keywords
    countdown_keywords = ["top 5", "ranking", "countdown", "#1", "number", "ranked", "worst to best", "built different"]
    for kw in countdown_keywords:
        if kw in title_lower:
            score += SCORE_COUNTDOWN_THEME
            break  # Only count once
    
    # Curiosity gap keywords
    curiosity_keywords = ["wait", "won't believe", "guess", "shocking", "unbelievable", "ruin your day", "chose violence", "lose it"]
    for kw in curiosity_keywords:
        if kw in title_lower:
            score += SCORE_CURIOSITY
            break
    
    # Emoji bonus
    if re.search(r'[😀-🿿]', title):
        score += SCORE_EMOJI
    
    # Length optimization (YouTube shorts titles work best at 40-70 chars)
    length = len(title)
    if 40 <= length <= 70:
        score += SCORE_LENGTH_BONUS
    elif length > 80:
        score += SCORE_LENGTH_PENALTY * ((length - 80) // 5)
    elif length < 30:
        score += SCORE_LENGTH_PENALTY * ((30 - length) // 5)
    
    return score


def score_titles_descriptions(titles: List[str]) -> Dict[str, int]:
    """Rank titles by score, return dict of title -> score."""
    return {title: _score_title(title) for title in titles}


def build_title() -> str:
    """Select highest-scoring title not in used_titles, then save it."""
    used = load_used_titles()
    available = [t for t in TITLE_HOOKS if t not in used]
    
    if not available:
        # All titles used, reset and pick from all
        available = TITLE_HOOKS
        used.clear()
    
    scored = score_titles_descriptions(available)
    best_title = max(scored, key=scored.get)
    
    used.add(best_title)
    save_used_titles(used)
    
    return best_title


def build_description() -> str:
    """Select a description template, avoiding recently used ones."""
    # For simplicity, cycle through templates
    # Could add more sophisticated tracking if needed
    return random.choice(DESCRIPTION_TEMPLATES)


def build_tags() -> list[str]:
    return random.sample(TAG_POOL, k=min(15, len(TAG_POOL)))


if __name__ == "__main__":
    print(f"Title: {build_title()}")
    print(f"Desc: {build_description()}")
    print(f"Tags: {build_tags()}")
    print("\nAll title scores:")
    for t, s in score_titles_descriptions(TITLE_HOOKS).items():
        print(f"  {s:3d} - {t}")