import hashlib
import logging
import os
import random
import re

import yaml
from flask import Flask, abort, jsonify, render_template, send_from_directory

logger = logging.getLogger(__name__)

HIDDEN_CATEGORIES = ['svetlana_anatolyevna', 'jokes']
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')

app = Flask(__name__)
# отдаём кириллицу как есть, а не \uXXXX-эскейпами (меньше трафика)
app.json.ensure_ascii = False

_CATEGORY_RE = re.compile(r'^[A-Za-z0-9_-]+$')

# Кеш на процесс: путь -> (mtime, size, quotes)
_cache: dict[str, tuple[float, int, list]] = {}
# Кеш на процесс: категория -> (version, hash)
_hash_cache: dict[str, tuple[str, str]] = {}


def _valid_category(category):
    return bool(category) and bool(_CATEGORY_RE.match(category))


def category_exists(category):
    return _valid_category(category) and os.path.isfile(
        os.path.join(DATA_DIR, category + '.yml')
    )


def list_categories():
    return sorted(
        os.path.splitext(f)[0] for f in os.listdir(DATA_DIR) if f.endswith('.yml')
    )


def load_category(category):
    """Список цитат категории; кеш до изменения файла."""
    path = os.path.join(DATA_DIR, category + '.yml')
    try:
        st = os.stat(path)
    except OSError:
        logger.warning("Cannot stat %s", path)
        return None
    key = str(path)
    cached = _cache.get(key)
    if cached and cached[0] == st.st_mtime and cached[1] == st.st_size:
        return cached[2]
    try:
        with open(path, encoding='utf-8') as f:
            quotes = yaml.safe_load(f) or []
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        logger.exception("Cannot read %s", path)
        return None
    _cache[key] = (st.st_mtime, st.st_size, quotes)
    return quotes


def items_hash(items):
    """Детерминированный SHA-256 от содержимого списка цитат.
    Считается от самих строк, а не от сырых байт файла, — не зависит от
    перезаездов/переформатирования. Клиенты сравнивают хэш со сохранённым,
    чтобы понять, нужно ли обновлять категорию."""
    h = hashlib.sha256()
    for item in items:
        h.update(str(item).encode('utf-8'))
        h.update(b'\0')
    return h.hexdigest()


def _version_of(category):
    """Версия файла категории; меняется при любом изменении содержимого."""
    path = os.path.join(DATA_DIR, category + '.yml')
    try:
        st = os.stat(path)
    except OSError:
        return ''
    return f'{category}:{st.st_mtime_ns}:{st.st_size}'


def get_category_hash(category):
    """Хэш категории; кеш до изменения файла."""
    version = _version_of(category)
    cached = _hash_cache.get(category)
    if cached and cached[0] == version:
        return cached[1]
    digest = items_hash(load_category(category) or [])
    _hash_cache[category] = (version, digest)
    return digest


@app.route('/')
def all():
    categories = list_categories()
    for i in HIDDEN_CATEGORIES:
        if i in categories:
            categories.remove(i)
    return render_template('main.html', categories=categories)


@app.route('/<category>')
def quotes_by_category(category):
    if not category_exists(category):
        abort(404)
    quotes = load_category(category) or []
    items = random.sample(quotes, min(10, len(quotes)))
    return render_template('quotes.html', items=items, category=category)


@app.route('/api/categories')
def api_categories():
    """Список категорий с количеством цитат и хэшем содержимого."""
    try:
        categories = [
            {
                'name': category,
                'total': len(load_category(category) or []),
                'hash': get_category_hash(category),
                'hidden': category in HIDDEN_CATEGORIES,
            }
            for category in list_categories()
        ]
    except OSError:
        logger.exception("Error on /api/categories")
        return jsonify({
            'success': False,
            'message': 'Не удалось прочитать категории',
        }), 503
    return jsonify({'success': True, 'categories': categories})


@app.route('/api/quotes/<category>')
def api_quotes_by_category(category):
    """Полный дамп категории; клиент перезабирает её только при смене хэша."""
    if not category_exists(category):
        abort(404)
    try:
        quotes = load_category(category)
    except Exception:
        logger.exception("Error on /api/quotes/%s", category)
        return jsonify({
            'success': False,
            'message': 'Не удалось прочитать категорию',
        }), 503
    if quotes is None:
        return jsonify({'success': False, 'message': 'Категория недоступна'}), 503
    return jsonify(quotes)


@app.route('/favicon.png')
def favicon():
    return send_from_directory('static', 'favicon.png')
