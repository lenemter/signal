# Медиатека, плейлисты, история и обрезки — как фронтенд работает с бэкендом

Все запросы выполняются с заголовком `Authorization: Bearer <access>`.

## Свои загрузки — на сервере

| Действие | Запрос |
|---|---|
| Список (новые первыми) | `GET /api/uploads` |
| Загрузка | `POST /api/uploads` — `multipart/form-data`, поле `file`. Название, исполнителя и обложку из тегов сервер достаёт сам |
| Название и исполнитель | `PATCH /api/uploads/{id}` — `{ "title": "...", "artist": "..." }` |
| Шаблонная обложка | `PUT /api/uploads/{id}/cover` — JSON `{ "cover": "template:<номер>" }` |
| Своя картинка | `PUT /api/uploads/{id}/cover` — `multipart/form-data`, поле `file`. Фронтенд уменьшает её до 600 px |
| Убрать обложку | `DELETE /api/uploads/{id}/cover` |
| Удаление | `DELETE /api/uploads/{id}` |
| Аудио для плеера | `audio_url` из ответа: `/api/uploads/{id}/stream?sig=…`, подписанная ссылка на 7 дней, с поддержкой Range |

Если у файла нет обложки, фронтенд показывает шаблонную из `src/shared/images/covers`. Какую именно — зависит от `id`, поэтому у одного файла она всегда одна и та же.

Треки, восстановленные из истории или очереди, приходят без ссылки на аудио. Перед запуском плеер берёт свежую ссылку через `GET /api/uploads/{id}`.

## Лайки — на сервере

- `PUT /api/music/tracks/{service}/{id}/like` — тело `{ title, artist, cover, duration }`, чтобы сервер мог сразу сохранить данные трека.
- `DELETE /api/music/tracks/{service}/{id}/like` — снять лайк.
- `GET /api/music/me/liked?offset=&limit=` — «Понравившиеся»: лайки на сайте и лайки из подключённых сервисов одним списком. Фронтенд берёт до 5 страниц по 100.

Сердечко меняется сразу (оптимистично в памяти через `createSyncedStore`). Если сервер ответил ошибкой, состояние возвращается обратно.

Если снять лайк с трека, лайкнутого в сервисе, сервер пытается снять его и там. Если сервис не дал (`synced: false`), трек скрывается из «Понравившихся» в текущей сессии.

## Свои и скрытые плейлисты — на сервере

- `GET`, `POST /api/playlists`
- `PATCH`, `DELETE /api/playlists/{id}`
- `GET`, `POST /api/playlists/{id}/tracks` и `DELETE /api/playlists/{id}/tracks/{service}/{service_id}`
- `POST`, `DELETE /api/music/playlists/{service}/{service_id}/hide` — скрытие/возврат плейлистов подключённых сервисов.

## История прослушивания и запуски плейлистов — на сервере

- `GET /api/history/tracks`, `POST /api/history/tracks` — последние 100 прослушанных треков (дедупликация по треку, новые первыми).
- `GET /api/history/playlists`, `POST /api/history/playlists` — время последнего запуска плейлистов для блока «Продолжить слушать».

## Обрезки треков — на сервере

- `GET /api/trims` — все сохранённые границы воспроизведения `{ start, end }`.
- `PUT /api/trims/{service}/{service_id}` — сохранить или обновить обрезку.
- `DELETE /api/trims/{service}/{service_id}` — сбросить обрезку (при удалении загрузки `local:{id}` сервер удаляет и её обрезку).

## Пока в браузере (`localStorage`)

- **Очередь и позиция плеера:** `signal-player-session:<email>`.
- **Громкость плеера:** `signal-volume`.
- **Флаги «больше не спрашивать» в подтверждениях:** `signal-skip-confirm:*`.
- **Токены и профиль текущей сессии:** `signal-tokens`, `signal-user`.

## Где это на фронтенде

- `src/shared/api.ts` — HTTP-клиент для всех эндпоинтов бэкенда
- `src/shared/syncedStore.ts` — общий реактивный стор с синхронизацией и сбросом при выходе
- `src/shared/library.ts` — свои загрузки
- `src/shared/favorites.ts` и `src/shared/likesSync.ts` — лайки и загрузка «Понравившихся»
- `src/shared/playlists.ts` — свои плейлисты
- `src/shared/history.ts` — история прослушивания треков и запусков плейлистов
- `src/shared/player/trims.ts` — обрезки треков
- `src/shared/useUploader.ts` — загрузка файлов
- `src/shared/usePlaylists.ts` — синхронизация данных пользователя и сборка плейлистов/волны для UI
- `src/widgets/TrackEditModal.tsx` — окно редактирования трека
