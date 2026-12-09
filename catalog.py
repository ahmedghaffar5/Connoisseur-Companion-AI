"""Read-only tools for an original fictional restaurant dataset."""
from pathlib import Path
import json

DATA = Path(__file__).resolve().parent / 'data'

def load(name):
    return json.loads((DATA / name).read_text(encoding='utf-8'))

def matches_name(query, name):
    q, n = query.casefold().strip(), name.casefold()
    return bool(q) and (q in n or n in q)

def get_restaurant_info(restaurant_name: str) -> str:
    """Search by full or partial restaurant name; return exact catalog details."""
    rows = [r for r in load('restaurants.json') if matches_name(restaurant_name, r['name'])]
    return json.dumps({'status': 'found' if rows else 'not_found', 'count': len(rows), 'results': rows}, ensure_ascii=False)

def recommend_by_vibe(vibe: str) -> str:
    """Search a vibe, cuisine, or neighborhood keyword, using the fictional catalog."""
    q = vibe.casefold().strip()
    rows = [r for r in load('restaurants.json') if q and any(q in field.casefold() for field in [r['cuisine'], r['neighborhood'], r['description'], *r['vibes']])]
    rows.sort(key=lambda r: (-r['rating'], r['name']))
    return json.dumps({'status': 'found' if rows else 'not_found', 'vibe_searched': vibe, 'structured_matches': rows[:5]}, ensure_ascii=False)

def get_review(restaurant_name: str) -> str:
    """Return a fictional sample review for a named restaurant."""
    row = next((r for r in load('reviews.json') if matches_name(restaurant_name, r['restaurant_name'])), None)
    return json.dumps({'status': 'found', **row} if row else {'status': 'not_found', 'message': 'No sample review found.'}, ensure_ascii=False)

def get_culinary_map() -> str:
    """Return the fictional culinary map resource."""
    return (DATA / 'culinary-map.txt').read_text(encoding='utf-8')
