import { useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import Grain from "../entities/Grain.tsx";
import Cover from "../entities/Cover.tsx";
import { Skeleton } from "../entities/Skeleton.tsx";
import MarqueeText from "../entities/MarqueeText.tsx";
import { fallbackCover } from "../shared/coverTemplates.ts";
import { formatTime } from "../shared/format.ts";
import { setTrackLiked, useIsTrackLiked } from "../shared/favorites.ts";
import { useAppContext } from "../shared/AppContext.tsx";
import PlayerFlow from "../entities/PlayerFlow.tsx";
import { openAddToPlaylist } from "../shared/playlists.ts";
import { showToast } from "../shared/toast.ts";
import { getTrim, MIN_TRIM_LENGTH, saveTrim, subscribeTrims } from "../shared/player/trims.ts";
import CloseIcon from "../shared/icons/close.svg?react";
import PlusIcon from "../shared/icons/plus.svg?react";
import type { PlayerControls } from "../shared/player/usePlayer.ts";
import { usePlayerProgress } from "../shared/player/progressStore.ts";
import type { Service, Track } from "../shared/types.ts";
import HeartIcon from "../shared/icons/heart.svg?react";
import HeartFilledIcon from "../shared/icons/heart-filled.svg?react";
import ShuffleIcon from "../shared/icons/shuffle.svg?react";
import PrevIcon from "../shared/icons/prev.svg?react";
import PlayIcon from "../shared/icons/play.svg?react";
import PauseIcon from "../shared/icons/pause.svg?react";
import NextIcon from "../shared/icons/next.svg?react";
import RepeatIcon from "../shared/icons/repeat.svg?react";
import QueueIcon from "../shared/icons/queue.svg?react";
import RadioIcon from "../shared/icons/radio.svg?react";
import VolumeIcon from "../shared/icons/volume.svg?react";
import VolumeOffIcon from "../shared/icons/volume-off.svg?react";
import EditorIcon from "../shared/icons/editor.svg?react";

type PlayerProps = {
    track: Track
    player: PlayerControls
    services: Service[]
    isQueueOpen: boolean
    onToggleQueue: () => void
    isMobile?: boolean
    isExpanded?: boolean
    isOpening?: boolean
    isClosing?: boolean
    onExpand?: () => void
    onCollapse?: () => void
    isPlaceholder?: boolean
    onPlayPlaceholder?: () => void
}

function rangeStyle(value: number, max: number): CSSProperties {
    const percent = max > 0 ? Math.min(value / max, 1) * 100 : 0;
    return { "--fill": percent + "%" } as CSSProperties;
}

function Player({ track, player, services, isQueueOpen, onToggleQueue, isMobile = false, isExpanded = false, isOpening = false, isClosing = false, onExpand, onCollapse, isPlaceholder = false, onPlayPlaceholder }: PlayerProps) {
    const { onStartTrackRadio, onOpenArtist } = useAppContext();
    const playerError = player.error;
    const playerExternalUrl = player.externalUrl;
    const trackTitle = track.title;
    const autoSkipAt = player.autoSkipAt;
    const cancelAutoSkipRef = useRef(player.cancelAutoSkip);
    cancelAutoSkipRef.current = player.cancelAutoSkip;
    const holdAutoSkipRef = useRef(player.holdAutoSkip);
    holdAutoSkipRef.current = player.holdAutoSkip;
    const shownErrorRef = useRef("");
    useEffect(() => {
        if (!playerError) {
            shownErrorRef.current = "";
            return;
        }
        const key = `${track.id}|${playerError}`;
        if (shownErrorRef.current === key) {
            return;
        }
        shownErrorRef.current = key;
        const reason = playerError.replace(/[.!\s]+$/, "");
        const base = trackTitle ? `«${trackTitle}» не играет. ${reason}.` : `${reason}.`;
        const link = playerExternalUrl ? { href: playerExternalUrl, label: "Открыть в сервисе" } : undefined;
        if (autoSkipAt === null) {
            showToast(base, link);
            return;
        }
        showToast(base, link, {
            action: { label: "Остаться", onClick: () => cancelAutoSkipRef.current() },
            countdown: {
                seconds: Math.max(1, Math.round((autoSkipAt - Date.now()) / 1000)),
                format: (seconds) => `Включу следующий через ${seconds} с`,
                pausedText: "Отсчёт на паузе",
                onHold: (isHeld) => holdAutoSkipRef.current(isHeld),
            },
        });
    }, [playerError, playerExternalUrl, trackTitle, track.id, autoSkipAt]);
    const openArtist = () => {
        const name = track.artists?.[0] ?? track.artist;
        if (!name) {
            return;
        }
        const hasServiceArtist = track.service !== undefined && track.service !== "vk" && track.service !== "local";
        onOpenArtist({
            service: hasServiceArtist ? track.service : undefined,
            serviceId: hasServiceArtist ? track.artistIds?.[0] : undefined,
            name,
        });
    };
    const isLiked = useIsTrackLiked(track);
    const [dragTime, setDragTime] = useState<number | null>(null);
    const volumeBeforeMute = useRef(0.7);
    const isDragging = useRef(false);
    const dragValue = useRef(0);
    const [trimDraft, setTrimDraft] = useState<{ start: number, end: number } | null>(null);
    const [isTrimClosing, setIsTrimClosing] = useState(false);
    const [isSavingTrim, setIsSavingTrim] = useState(false);
    const closeTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
    const trimOpRef = useRef(0);
    const [fillAnimating, setFillAnimating] = useState(false);
    const fillTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

    function animateFill() {
        clearTimeout(fillTimer.current);
        setFillAnimating(true);
        fillTimer.current = setTimeout(() => setFillAnimating(false), 320);
    }

    useEffect(() => () => {
        trimOpRef.current += 1;
        clearTimeout(closeTimer.current);
        clearTimeout(fillTimer.current);
    }, []);

    const { setTrimPreview, setTrimHold } = player;
    useEffect(() => {
        setTrimPreview(trimDraft ?? undefined);
    }, [trimDraft, setTrimPreview]);
    useEffect(() => () => {
        setTrimPreview(undefined);
        setTrimHold(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    function holdWhileDragging() {
        setTrimHold(true);
        document.addEventListener("pointerup", () => setTrimHold(false), { once: true });
    }

    function beginTrimClose() {
        trimOpRef.current += 1;
        setIsTrimClosing(true);
        animateFill();
        closeTimer.current = setTimeout(() => {
            setTrimDraft(null);
            setIsTrimClosing(false);
        }, 180);
    }

    function closeTrim() {
        if (!trimDraft || isTrimClosing || isSavingTrim) {
            return;
        }
        beginTrimClose();
    }
    const canTrim = Boolean(track.service && track.serviceId);
    const [savedTrim, setSavedTrim] = useState(() => getTrim(track));

    useEffect(() => {
        setSavedTrim(getTrim(track));
        return subscribeTrims(() => setSavedTrim(getTrim(track)));
    }, [track]);

    const { currentTime, duration } = usePlayerProgress();
    const service = services.find((item) => item.code === track.source);
    const sourceName = track.source === "ФАЙЛ" ? "Моя музыка" : service?.name ?? track.source;
    const time = Math.min(currentTime, duration || currentTime);
    const shownTime = dragTime ?? time;

    useEffect(() => {
        function handleKey(event: KeyboardEvent) {
            const target = event.target as HTMLElement;
            const isTyping = ["INPUT", "TEXTAREA", "SELECT", "BUTTON"].includes(target.tagName) || target.isContentEditable;
            if (event.code === "Space" && !isTyping) {
                event.preventDefault();
                player.togglePlay();
            }
        }
        document.addEventListener("keydown", handleKey);
        return () => document.removeEventListener("keydown", handleKey);
    }, [player]);

    function startDrag() {
        isDragging.current = true;
        dragValue.current = time;
        setDragTime(time);
        document.addEventListener("pointerup", finishDrag, { once: true });
    }

    function finishDrag() {
        isDragging.current = false;
        player.seek(dragValue.current);
        setDragTime(null);
    }

    function clampToTrim(value: number) {
        const range = trimDraft ?? savedTrim;
        if (!range) {
            return value;
        }
        return Math.min(Math.max(value, range.start), Math.max(range.start, range.end - 0.5));
    }

    function handleProgressChange(rawValue: number) {
        const value = clampToTrim(rawValue);
        if (isDragging.current) {
            dragValue.current = value;
            setDragTime(value);
        } else {
            player.seek(value);
        }
    }

    const pieceStart = savedTrim && duration > 0 ? savedTrim.start : 0;
    const pieceLength = savedTrim && duration > 0 ? Math.min(savedTrim.end, duration) - savedTrim.start : duration;
    const pieceTime = Math.min(Math.max(0, shownTime - pieceStart), pieceLength);

    const isEditingTrim = trimDraft !== null && !isTrimClosing;
    const fillLeft = isEditingTrim && trimDraft ? trimDraft.start / duration * 100 : 0;
    const fillWidth = isEditingTrim && trimDraft
        ? (trimDraft.end - trimDraft.start) / duration * 100
        : pieceLength > 0 ? pieceTime / pieceLength * 100 : 0;

    const editTime = clampToTrim(shownTime);

    const thumbRatio = isEditingTrim
        ? (duration > 0 ? Math.min(1, Math.max(0, editTime / duration)) : 0)
        : (pieceLength > 0 ? pieceTime / pieceLength : 0);

    function openTrim() {
        if (isSavingTrim) {
            return;
        }
        if (!canTrim) {
            showToast("Демо-трек нельзя обрезать");
            return;
        }
        if (duration <= 0) {
            showToast("Обрезать можно, когда трек загрузится");
            return;
        }
        clearTimeout(closeTimer.current);
        trimOpRef.current += 1;
        setIsSavingTrim(false);
        setIsTrimClosing(false);
        animateFill();
        setTrimDraft(savedTrim ? { ...savedTrim } : { start: 0, end: duration });
    }

    function changeTrimStart(value: number) {
        if (!trimDraft) {
            return;
        }
        const start = Math.min(value, trimDraft.end - MIN_TRIM_LENGTH);
        setTrimDraft({ ...trimDraft, start: Math.max(0, start) });
    }

    function changeTrimEnd(value: number) {
        if (!trimDraft) {
            return;
        }
        const end = Math.max(value, trimDraft.start + MIN_TRIM_LENGTH);
        setTrimDraft({ ...trimDraft, end: Math.min(duration, end) });
    }

    async function confirmTrim() {
        if (!trimDraft || isSavingTrim || isTrimClosing) {
            return;
        }
        const op = trimOpRef.current;
        const { start, end } = trimDraft;
        const isWhole = start <= 0.5 && end >= duration - 0.5;
        setIsSavingTrim(true);
        try {
            await saveTrim(track, start, end, duration);
            if (trimOpRef.current !== op) {
                return;
            }
            if (!isWhole) {
                showToast("Трек обрезан: " + formatTime(Math.floor(start)) + " — " + formatTime(Math.floor(end)));
            }
            setIsSavingTrim(false);
            beginTrimClose();
        } catch (err) {
            if (trimOpRef.current === op) {
                setIsSavingTrim(false);
                showToast(err instanceof Error ? err.message : "Не удалось сохранить обрезку");
            }
        }
    }

    function toggleLike() {
        setTrackLiked(track, !isLiked).catch(() => {});
    }

    function toggleMute() {
        if (player.volume > 0) {
            volumeBeforeMute.current = player.volume;
            player.setVolume(0);
        } else {
            player.setVolume(volumeBeforeMute.current || 0.7);
        }
    }

    const repeatTitle = player.repeat === "one" ? "Повтор трека включён" : "Повторять трек";

    const likeButton = isPlaceholder ? null : (
        <button className="icon-button like-toggle" title={isLiked ? "Убрать из избранного" : "В избранное"} aria-pressed={isLiked} onClick={toggleLike}>
            {isLiked ? <HeartFilledIcon width={26} height={26}/> : <HeartIcon width={26} height={26}/>}
        </button>
    );

    const playButton = (
        <button
            className={player.isLoading ? "icon-button big play-button loading" : "icon-button big play-button"}
            title={isPlaceholder ? "Слушать волну" : player.isPlaying ? "Пауза" : "Играть"}
            aria-label={isPlaceholder ? "Слушать волну" : player.isPlaying ? "Пауза" : "Играть"}
            disabled={isPlaceholder && !onPlayPlaceholder}
            onClick={isPlaceholder ? onPlayPlaceholder : player.togglePlay}
        >
            {player.isPlaying ? <PauseIcon width={22} height={22}/> : <PlayIcon width={22} height={22}/>}
        </button>
    );

    const controls = (
        <div className="player-controls">
            <button
                className={[
                    "icon-button mode",
                    player.isShuffle ? "active" : "",
                    player.isEndless ? "mode-hidden" : "",
                ].filter(Boolean).join(" ")}
                title={player.isShuffle ? "Перемешивание включено" : "Перемешать"}
                aria-hidden={player.isEndless}
                tabIndex={player.isEndless ? -1 : undefined}
                disabled={player.isEndless || isPlaceholder}
                onClick={player.toggleShuffle}
            >
                <ShuffleIcon/>
            </button>
            <button className="icon-button" title="Предыдущий трек" aria-label="Предыдущий трек" disabled={isPlaceholder} onClick={player.prev}>
                <PrevIcon width={22} height={22}/>
            </button>
            {playButton}
            <button className="icon-button" title="Следующий трек" aria-label="Следующий трек" onClick={player.next} disabled={!player.hasNext || isPlaceholder}>
                <NextIcon width={22} height={22}/>
            </button>
            <button
                className={player.repeat !== "off" ? "icon-button mode active" : "icon-button mode"}
                title={repeatTitle}
                aria-pressed={player.repeat === "one"}
                disabled={isPlaceholder}
                onClick={player.cycleRepeat}
            >
                <RepeatIcon/>
            </button>
        </div>
    );

    const progressTrack = (
        <div className={["progress-track", fillAnimating ? "animating" : "", player.isLoading ? "is-loading" : ""].filter(Boolean).join(" ")}>
            <span className="progress-rail"/>
            <span className="progress-fill" style={{ left: fillLeft + "%", width: fillWidth + "%" }}/>
            <span
                className={duration === 0 || isPlaceholder ? "progress-thumb disabled" : "progress-thumb"}
                style={{ "--pos": thumbRatio } as CSSProperties}
            />
            {trimDraft ? (
                <div className={isTrimClosing ? "trim-range closing" : "trim-range"}>
                    <input
                        className="trim-position"
                        type="range"
                        min={0}
                        max={duration}
                        step={0.1}
                        value={editTime}
                        title={"Сейчас " + formatTime(Math.floor(editTime))}
                        aria-label="Перемотка"
                        onPointerDown={startDrag}
                        onChange={(event) => handleProgressChange(Number(event.target.value))}
                    />
                    <input
                        className="trim-handle"
                        type="range"
                        min={0}
                        max={duration}
                        step={0.1}
                        value={trimDraft.start}
                        disabled={isSavingTrim || isTrimClosing}
                        aria-label="Начало обрезки"
                        onPointerDown={holdWhileDragging}
                        onChange={(event) => changeTrimStart(Number(event.target.value))}
                    />
                    <input
                        className="trim-handle"
                        type="range"
                        min={0}
                        max={duration}
                        step={0.1}
                        value={trimDraft.end}
                        disabled={isSavingTrim || isTrimClosing}
                        aria-label="Конец обрезки"
                        onPointerDown={holdWhileDragging}
                        onChange={(event) => changeTrimEnd(Number(event.target.value))}
                    />
                </div>
            ) : (
                <input
                    className="range-input progress-input"
                    type="range"
                    min={0}
                    max={pieceLength || 0}
                    step={0.1}
                    value={pieceTime}
                    disabled={duration === 0 || isPlaceholder}
                    title="Перемотка"
                    aria-label="Перемотка"
                    onPointerDown={startDrag}
                    onChange={(event) => handleProgressChange(Number(event.target.value) + pieceStart)}
                />
            )}
        </div>
    );

    const progressRow = (
        <div className="progress-row">
            <span className="progress-time">{formatTime(Math.floor(isEditingTrim && trimDraft ? trimDraft.start : pieceTime))}</span>
            {progressTrack}
            <span className="progress-time">{formatTime(Math.floor(isEditingTrim && trimDraft ? trimDraft.end : isPlaceholder ? 0 : pieceLength))}</span>
            {trimDraft && (
                <div className={isTrimClosing ? "trim-actions closing" : "trim-actions"}>
                    <button className="trim-button" title="Отменить" aria-label="Отменить обрезку" disabled={isSavingTrim || isTrimClosing} onClick={closeTrim}>
                        <CloseIcon width={16} height={16}/>
                    </button>
                    <button className="trim-button confirm" title="Сохранить обрезку" aria-label="Сохранить обрезку" disabled={isSavingTrim || isTrimClosing} onClick={confirmTrim}>
                        <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <path d="M5 12.5l4.5 4.5L19 7.5"/>
                        </svg>
                    </button>
                </div>
            )}
        </div>
    );

    const trimToggleClass = trimDraft || savedTrim ? "trim-toggle active" : "trim-toggle";
    const toggleTrim = () => (trimDraft && !isTrimClosing ? closeTrim() : openTrim());

    const miniRatio = pieceLength > 0 ? pieceTime / pieceLength : 0;
    const miniPlayer = (
        <footer className="mini-player" inert={isExpanded}>
            <PlayerFlow isPlaying={player.isPlaying}/>
            <Grain/>
            {isPlaceholder ? (
                <span className="mini-player-open player-placeholder" aria-label="Трек не выбран">
                    <Skeleton className="cover row on-accent"/>
                    <span className="mini-player-info player-placeholder-lines">
                        <Skeleton className="on-accent" width={140} height={13} radius={6}/>
                        <Skeleton className="on-accent" width={90} height={10} radius={5}/>
                    </span>
                </span>
            ) : (
                <button className="mini-player-open" title="Открыть плеер" onClick={onExpand}>
                    <Cover src={track.cover} size="row" fallback={fallbackCover(track.id)} onAccent/>
                    <span className="mini-player-info">
                        <MarqueeText className="mini-player-title" text={track.title}/>
                        <span className="mini-player-artist"><span className="mini-player-artist-name">{track.artist}</span><span className="player-badge" title={"Играет из " + sourceName}>{track.source}</span></span>
                    </span>
                </button>
            )}
            {likeButton}
            {playButton}
            <span className={player.isLoading ? "mini-player-progress is-loading" : "mini-player-progress"} aria-hidden="true">
                <span style={{ width: miniRatio * 100 + "%" }}/>
            </span>
        </footer>
    );

    if (isMobile && !isExpanded) {
        return miniPlayer;
    }

    if (isMobile) {
        const queuePosition = player.isEndless
            ? "ВОЛНА ДНЯ"
            : player.queue.length > 1 ? "ОЧЕРЕДЬ · " + (player.index + 1) + " / " + player.queue.length : "СЕЙЧАС ИГРАЕТ";
        return (
            <>
            {miniPlayer}
            <div className={["player-sheet", trimDraft ? "trimming" : "", isOpening ? "opening" : "", isClosing ? "closing" : ""].filter(Boolean).join(" ")} role="dialog" aria-label="Плеер">
                <header className="player-sheet-head">
                    <button className="icon-button" aria-label="Свернуть плеер" onClick={onCollapse}>
                        <svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                            <path d="M6 9l6 6 6-6"/>
                        </svg>
                    </button>
                    <span className="player-sheet-label">{queuePosition}</span>
                    <span className="player-sheet-spacer"/>
                </header>

                <a className="player-sheet-cover" href={track.externalUrl ?? "#"} target={track.externalUrl ? "_blank" : undefined} rel="noreferrer" aria-label={"Открыть «" + track.title + "» в сервисе"}>
                    <Cover src={track.cover} size="card" fallback={fallbackCover(track.id)}/>
                </a>

                <div className="player-sheet-title">
                    <div className="player-sheet-text">
                        <h2><MarqueeText text={track.title}/></h2>
                        <span>
                            <button
                                type="button"
                                className="player-artist-link player-sheet-artist"
                                title={"Открыть «" + track.artist + "»"}
                                onClick={() => {
                                    openArtist();
                                    onCollapse?.();
                                }}
                            >
                                {track.artist}
                            </button>
                            <span className="player-badge" title={"Играет из " + sourceName}>{track.source}</span>
                            {track.edited && <span className="player-badge">С ПРАВКАМИ</span>}
                            {savedTrim && <EditorIcon width={14} height={14} aria-label="Трек обрезан"/>}
                        </span>
                    </div>
                    {likeButton}
                </div>

                <div className={isEditingTrim ? "player-sheet-progress trimming" : "player-sheet-progress"}>
                    {progressRow}
                </div>

                {controls}

                <div className="player-sheet-actions">
                    <button className={trimToggleClass} aria-pressed={trimDraft !== null} disabled={!canTrim || isSavingTrim || isTrimClosing} title={!canTrim ? "Демо-трек нельзя обрезать" : undefined} onClick={toggleTrim}>
                        <EditorIcon width={20} height={20}/>
                        Обрезать
                    </button>
                    <button onClick={() => openAddToPlaylist(track)}>
                        <PlusIcon width={20} height={20}/>
                        В плейлист
                    </button>
                    {track.service && track.serviceId && (
                        <button onClick={() => onStartTrackRadio(track)}>
                            <RadioIcon width={20} height={20}/>
                            Радио
                        </button>
                    )}
                    <button className={isQueueOpen ? "active" : ""} aria-expanded={isQueueOpen} onClick={onToggleQueue}>
                        <QueueIcon width={20} height={20}/>
                        Очередь
                    </button>
                </div>
            </div>
            </>
        )
    }

    return (
        <footer className={trimDraft ? "player trimming" : "player"}>
            <PlayerFlow isPlaying={player.isPlaying}/>
            <Grain/>

            {isPlaceholder ? (
                <div className="player-track player-placeholder" aria-label="Трек не выбран">
                    <Skeleton className="cover now-playing on-accent"/>
                    <div className="player-info player-placeholder-lines">
                        <Skeleton className="on-accent" width={180} height={15} radius={6}/>
                        <Skeleton className="on-accent" width={110} height={11} radius={5}/>
                    </div>
                </div>
            ) : (
            <div className="player-track">
                <a href={track.externalUrl ?? "#"} target={track.externalUrl ? "_blank" : undefined} rel="noreferrer" title={"Открыть «" + track.title + "»"}>
                    <Cover src={track.cover} size="now-playing" fallback={fallbackCover(track.id)} onAccent/>
                </a>
                <div className="player-info">
                    <MarqueeText className="player-title" text={track.title}/>
                    <span className="player-meta">
                        <button type="button" className="player-artist-link player-artist" title={"Открыть «" + track.artist + "»"} onClick={openArtist}>
                            {track.artist}
                        </button>
                        <span className="player-source">
                            <span className="player-badge" title={"Играет из " + sourceName}>{track.source}</span>
                            {track.edited && <span className="player-badge">С ПРАВКАМИ</span>}
                            {savedTrim && (
                                <span
                                    className="player-badge player-badge-icon"
                                    title={"Обрезан: играет " + formatTime(Math.floor(savedTrim.start)) + " — " + formatTime(Math.floor(savedTrim.end))}
                                    aria-label="Трек обрезан"
                                >
                                    <EditorIcon width={12} height={12}/>
                                </span>
                            )}
                        </span>
                    </span>
                </div>
            </div>
            )}

            <div className="player-center">
                {controls}

                {progressRow}

            </div>

            <div className="player-right">
                {likeButton}
                {!isPlaceholder && (
                    <button className="icon-button" title="Добавить в плейлист" onClick={() => openAddToPlaylist(track)}>
                        <PlusIcon width={24} height={24}/>
                    </button>
                )}
                {!isPlaceholder && track.service && track.serviceId && (
                    <button
                        className="icon-button"
                        title="Радио по треку"
                        aria-label="Радио по треку"
                        onClick={() => onStartTrackRadio(track)}
                    >
                        <RadioIcon/>
                    </button>
                )}
                <span className="player-divider" aria-hidden="true"/>
                <button
                    className={"icon-button " + trimToggleClass}
                    title={!canTrim ? "Демо-трек нельзя обрезать" : trimDraft ? "Отменить редактирование" : "Обрезать трек"}
                    aria-pressed={trimDraft !== null}
                    disabled={!canTrim || isSavingTrim || isTrimClosing}
                    onClick={toggleTrim}
                >
                    <EditorIcon/>
                </button>
                <button
                    className={isQueueOpen ? "icon-button queue-toggle active" : "icon-button queue-toggle"}
                    title="Очередь"
                    aria-expanded={isQueueOpen}
                    disabled={isPlaceholder}
                    onClick={onToggleQueue}
                >
                    <QueueIcon/>
                </button>
                <button className="icon-button volume-toggle" title={player.volume > 0 ? "Выключить звук" : "Включить звук"} onClick={toggleMute}>
                    {player.volume > 0 ? <VolumeIcon/> : <VolumeOffIcon/>}
                </button>
                <input
                    className="range-input volume-input"
                    type="range"
                    min={0}
                    max={1}
                    step={0.01}
                    value={player.volume}
                    style={rangeStyle(player.volume, 1)}
                    title="Громкость"
                    onChange={(event) => player.setVolume(Number(event.target.value))}
                />
            </div>
        </footer>
    )
}

export default Player
