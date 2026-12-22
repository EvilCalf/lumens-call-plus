"""Built-in deck identity and the AI content used by a match."""
import hashlib
import json


def content_dir(game):
    return game.tree / 'content' / 'game'


def catalog(game):
    entries = json.loads((content_dir(game) / 'enemy_decks.json').read_text(encoding='utf-8-sig'))
    decks = {entry['id']: {key: entry[key] for key in
                          ('id', 'name', 'tier', 'strategy_summary', 'main', 'extra')
                          if key in entry} for entry in entries}
    if len(decks) != len(entries):
        raise ValueError('duplicate built-in deck IDs')
    return decks


def ai_content(game):
    root = content_dir(game)
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for name in ('bot_profiles', 'dialogue')
            for path in sorted((root / name).glob('*.json'))}
