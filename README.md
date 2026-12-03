# quote_gun

Сервис с подборками цитат: «а что сказать?». Цитаты лежат в YAML-файлах по
категориям, отдаются как HTML-страницы и JSON API. БД не используется.

## Как это работает

- Каждая категория — один файл `data/<category>.yml` с плоским списком строк:

  ```yaml
  - майонез
  - кровь у тебя в крови
  - не важно кто рядом важно почом редис
  ```

- Файл `data/<name>.yml` автоматически становится категорией `<name>`:
  - HTML-страница: `/<name>` (показывает 10 случайных цитат, клик — копировать)
  - JSON-выгрузка: `/api/quotes/<name>`
  - имя категории валидируется регуляркой `[A-Za-z0-9_-]+` — `../etc/passwd`
    и подобное отбивается `404` ещё до обращения к файловой системе.
- Файлы кешируются в памяти процесса: перечитываются только при изменении
  `mtime` или размера. Рестарт после правки не нужен.
- `HIDDEN_CATEGORIES` в `app.py` — категории, которые не показываются на
  главной (`/`), но остаются доступны по прямой ссылке и в API (с флагом
  `hidden: true`).

## Требования

- Python 3.10+
- Flask, PyYAML

## Локальный запуск

```bash
flask --app app run --port 8002    # http://127.0.0.1:8002
# или через gunicorn:
gunicorn -w 2 -b 127.0.0.1:8002 app:app
```

## Наполнение

Просто отредактируйте `data/<category>.yml` (или создайте новый файл —
категория появится сразу). Первый запрос после правки перечитает файл по
изменившемуся `mtime`.

Исторически данные выгружались из MongoDB — см. `scripts/mongo_to_yamls.py`
(одноразовый скрипт, создаёт `data/*.yml` из коллекции `quotes`).

## Продакшен (systemd + nginx + gunicorn)

```bash
ln -sf /root/quote_gun/systemd.conf /etc/systemd/system/quote_gun.service
systemctl daemon-reload
systemctl enable --now quote_gun

ln -sf /root/quote_gun/deploy/nginx.conf \
  /etc/nginx/sites-enabled/quote_gun
nginx -t && systemctl restart nginx
```

Gunicorn слушает `0.0.0.0:8002` (`app:app`), nginx (см. `deploy/nginx.conf`) терминит
TLS для `quotegun.usachborodach.ru`, режет юзер-агенты сканеров, ограничивает
rps/коннекты и **сжимает ответы gzip** (`gzip_proxied any`, `comp_level 6`) —
JSON с кириллицей сжимается в ~4–6 раз. Сжатие делается на nginx, не в приложении.

Gunicorn работает с 4 воркерами. У каждого свой кеш в памяти; при изменении
файла все увидят новый `mtime` на первом же запросе после правки.

## HTTP API

| Метод | Путь | Что отдаёт |
|---|---|---|
| `GET` | `/` | HTML, список категорий (без скрытых) |
| `GET` | `/<category>` | HTML, 10 случайных цитат категории |
| `GET` | `/api/categories` | `{success, categories: [{name, total, hash, hidden}, …]}` |
| `GET` | `/api/quotes/<category>` | полный дамп категории: `["цитата", …]` |

`hash` в `/api/categories` — детерминированный SHA-256 от содержимого
категории (строки цитат в порядке следования в файле, разделены `\0`).
Клиенту достаточно сравнить его со сохранённым, чтобы понять, нужно ли
перезаливать категорию через `/api/quotes/<category>`. Хэш не зависит от
`mtime` и переездов сервера — меняется только при реальном изменении цитат.

Пример:

```bash
curl -s https://quotegun.usachborodach.ru/api/categories \
  | jq '.categories[] | {name, total, hash}'
# {"name": "wolf", "total": 6, "hash": "5b709bbf…"}

curl -s https://quotegun.usachborodach.ru/api/quotes/wolf | jq '.[0]'
# "майонез"
```

Ошибки API отдаются в формате `{success: false, message: "…"}` с кодом `503`
(не удалось прочитать данные) или `404` (нет такой категории).

## Роутинг: важное

- `/<category>` — единственный динамический шаблон; Werkzeug отдаёт
  приоритет статическим сегментам, так что `/api/...` и `/favicon.png`
  он не перекрывает.
- Если файла `data/<category>.yml` нет — `404`.
