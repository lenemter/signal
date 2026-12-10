import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Navbar from "./widgets/Navbar.tsx";
import Header from "./widgets/Header.tsx";
import MainPage from "./pages/MainPage.tsx";
import AuthPage from "./pages/AuthPage.tsx";
import Player from "./widgets/Player.tsx";
import { tracks as demoTracks } from "./shared/data.ts";
import { addToHistory, getHistory, removeFromHistory } from "./shared/history.ts";
import { loadSession, saveSession } from "./shared/player/session.ts";
import { createWaveStream } from "./shared/waveStream.ts";
import { getTrackIdentity } from "./shared/track.ts";
import type { Service, Track, User, UserFile } from "./shared/types.ts";
import type { ServiceId } from "./shared/music/types.ts";
import { fetchMe, fetchNextWaveTracks, fetchServices, fetchTrackRadio, loadUser, refreshTokens, sendRecommendationFeedback, subscribeAuthExpired } from "./shared/api.ts";
import { clearLocalData } from "./shared/clearLocalData.ts";
import { trackFromRead } from "./shared/music/convert.ts";
import type { FeedbackAction } from "./shared/music/types.ts";
import { defaultServices } from "./shared/music/services.ts";
import { usePlayer } from "./shared/player/usePlayer.ts";
import { fetchUploads } from "./shared/library.ts";
import { AppContext } from "./shared/AppContext.tsx";
import { dropTrim } from "./shared/player/trims.ts";
import { usePlaylists } from "./shared/usePlaylists.ts";
import { homeRoute } from "./shared/route.ts";
import type { ArtistRef, SearchCollectionRef, SearchFilter } from "./shared/route.ts";
import { useOverlayHistory } from "./shared/useOverlayHistory.ts";
import type { LibraryPlaylist } from "./shared/usePlaylists.ts";
import { createPlaylist, deletePlaylist, renamePlaylist, subscribeAddToPlaylist } from "./shared/playlists.ts";
import PlaylistNameModal from "./widgets/PlaylistNameModal.tsx";
import AddToPlaylistModal from "./widgets/AddToPlaylistModal.tsx";
import ConfirmModal from "./widgets/ConfirmModal.tsx";
import Toast from "./widgets/Toast.tsx";
import ThemeDebug from "./widgets/ThemeDebug.tsx";
import QueuePanel from "./widgets/QueuePanel.tsx";
import { confirmAction, dismissAllConfirms, getConfirmOpen, subscribeConfirmOpen } from "./shared/confirm.ts";
import { trackCount } from "./shared/format.ts";
import { showToast } from "./shared/toast.ts";
import MobileTabBar from "./widgets/MobileTabBar.tsx";
import type { MobileTab } from "./widgets/MobileTabBar.tsx";
import { useIsMobile } from "./shared/useIsMobile.ts";
import { preloadWhenIdle } from "./shared/lazyWithPreload.ts";
import { useSiteWaveTheme } from "./shared/waveTheme.ts";
import { useFlowSurface } from "./shared/flowSurface.ts";
import { ArtistPage, LibraryPage, SourcesModal, TrackEditModal, lazyViewPreloads } from "./shared/lazyViews.ts";

type NameModal = { mode: "create", track?: Track } | { mode: "rename", playlist: LibraryPlaylist }

function App() {
    const [user, setUser] = useState<User | null>(loadUser());
    const isLoggedIn = user !== null;
    useSiteWaveTheme(true);

    useEffect(() => {
        if (isLoggedIn) {
            return preloadWhenIdle(lazyViewPreloads);
        }
    }, [isLoggedIn]);
    const [initialSession] = useState(() => {
        const session = loadSession();
        if (session) {
            return session;
        }
        const recent = getHistory().slice(0, 10);
        return { queue: recent.length > 0 ? recent : demoTracks, index: 0, waveSeed: undefined };
    });
    const player = usePlayer(initialSession.queue, initialSession.index);
    useFlowSurface(isLoggedIn, player.isPlaying);
    const currentTrack = player.currentTrack ?? initialSession.queue[0];
    const isPlaceholderTrack = demoTracks.some((track) => track.id === currentTrack.id);
    const [waveSeed, setWaveSeed] = useState<string | undefined>(initialSession.waveSeed);
    const [isWaveResumed, setIsWaveResumed] = useState(initialSession.waveSeed === undefined);
    const playingTrack = player.isPlaying ? player.currentTrack : undefined;

    useEffect(() => {
        if (playingTrack) {
            addToHistory(playingTrack);
        }
    }, [playingTrack]);
    const [services, setServices] = useState<Service[]>(defaultServices);
    const [disabledSearchServices, setDisabledSearchServices] = useState<ServiceId[]>([]);
    const isMobile = useIsMobile();
    const [files, setFiles] = useState<UserFile[]>([]);
    const [servicesReady, setServicesReady] = useState(false);
    const { playlists, serviceErrors, isLoading: isLoadingPlaylists, recentTracks, continuePlaylists, wave, refreshWave, togglePlaylistHidden } = usePlaylists(user, services, files, servicesReady);
    const [nameModal, setNameModal] = useState<NameModal | null>(null);
    const [trackToAdd, setTrackToAdd] = useState<Track | null>(null);
    const [editingFile, setEditingFile] = useState<UserFile | null>(null);
    const [hasConfirm, setHasConfirm] = useState(getConfirmOpen);
    useEffect(() => subscribeConfirmOpen(setHasConfirm), []);
    const hasDialog = trackToAdd !== null || nameModal !== null || editingFile !== null || hasConfirm;
    const closeDialogs = useCallback(() => {
        setTrackToAdd(null);
        setNameModal(null);
        setEditingFile(null);
        dismissAllConfirms();
    }, []);
    const {
        route,
        navigate,
        isSourcesOpen,
        isPlayerExpanded,
        isSheetOpening,
        isSheetClosing,
        queueState,
        isQueueOpen,
        openOverlay,
        closeOverlay,
    } = useOverlayHistory(isMobile, hasDialog, closeDialogs);
    const { page, query: searchQuery, searchFilter = "all", playlistId: openPlaylistId, collection: searchCollection = null, artist: openArtistRef = null } = route;

    const activeWaveSeed = player.isEndless ? waveSeed : isWaveResumed ? undefined : waveSeed;

    useEffect(() => {
        if (user) {
            saveSession(player.queue, player.index, activeWaveSeed);
        }
    }, [user, player.queue, player.index, activeWaveSeed]);

    useEffect(() => {
        if (!user) {
            player.setOnPlaybackEvent(null);
            return;
        }
        const actionMap: Record<"start" | "complete" | "skip", FeedbackAction> = {
            start: "play_start",
            complete: "play_complete",
            skip: "skip",
        };
        player.setOnPlaybackEvent(({ type, track, listenedSeconds }) => {
            if (!track.service || !track.serviceId) {
                return;
            }
            sendRecommendationFeedback({
                service: track.service,
                service_id: track.serviceId,
                action: actionMap[type],
                listened_ms: Math.max(0, Math.round(listenedSeconds * 1000)),
                duration_ms: Math.max(0, Math.round((track.duration || 0) * 1000)),
                title: track.title,
                artist: track.artist,
            }).catch(() => {});
        });
        return () => {
            player.setOnPlaybackEvent(null);
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [user]);

    const wavePrefetchingRef = useRef(false);
    function buildEndlessWaveStream(tracks: Track[], seed: string, recent: Track[] = []) {
        const stream = createWaveStream(tracks, seed, recent, {
            onLowBuffer: (seenKeys) => {
                if (!user || wavePrefetchingRef.current) {
                    return;
                }
                wavePrefetchingRef.current = true;
                const seedTrack = player.currentTrack;
                fetchNextWaveTracks({
                    limit: 15,
                    exclude: seenKeys.slice(-40),
                    seedService: seedTrack?.service,
                    seedServiceId: seedTrack?.serviceId,
                })
                    .then((res) => {
                        if (res.tracks.length > 0) {
                            stream.appendTracks(res.tracks.map(trackFromRead));
                        }
                    })
                    .catch(() => {})
                    .finally(() => {
                        wavePrefetchingRef.current = false;
                    });
            },
        });
        return stream;
    }

    const canResumeWave = !isWaveResumed && waveSeed !== undefined && wave.tracks.length > 1;
    useEffect(() => {
        if (!canResumeWave || !waveSeed) {
            return;
        }
        const stream = buildEndlessWaveStream(wave.tracks, waveSeed + ":resume:" + Date.now(), player.queue);
        player.setExtend(stream.take);
        setIsWaveResumed(true);
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [canResumeWave]);

    function playWave(seed: string) {
        const stream = buildEndlessWaveStream(wave.tracks, seed + ":" + Date.now(), player.currentTrack ? [player.currentTrack] : []);
        let first = stream.take(Math.min(4, wave.tracks.length));
        if (first.length > 1 && player.currentTrack && getTrackIdentity(first[0]) === getTrackIdentity(player.currentTrack)) {
            first = [...first.slice(1), ...stream.take(1)];
        }
        if (first.length === 0) {
            return;
        }
        setWaveSeed(seed);
        setIsWaveResumed(true);
        player.playTrack(first[0], first, stream.canRepeat ? stream.take : undefined);
    }

    useEffect(() => subscribeAddToPlaylist(setTrackToAdd), []);

    function selectMobileTab(tab: MobileTab) {
        if (tab === "sources") {
            if (!isSourcesOpen) {
                openOverlay("sources");
            }
            return;
        }
        navigate({ page: tab, playlistId: null, query: "" });
    }

    const mobileTab: MobileTab = isSourcesOpen
        ? "sources"
        : page === "library" ? "library" : "home";

    function openPlaylist(id: string | null) {
        navigate({ page: "library", playlistId: id, query: "" });
    }

    function setSearchQuery(query: string) {
        if (query !== "" && route.page === "artist") {
            navigate({ ...homeRoute, query });
            return;
        }
        navigate({ ...route, query, searchFilter: "all", collection: null });
    }

    function setSearchFilter(filter: SearchFilter) {
        navigate({ ...route, searchFilter: filter, collection: null });
    }

    function openSearchCollection(collection: SearchCollectionRef | null) {
        navigate({ ...route, page: route.page === "library" ? "library" : "search", collection });
    }

    const trackRadioBusyRef = useRef(false);
    const trackRadioPrefetchRef = useRef(false);

    async function startTrackRadio(track: Track) {
        if (trackRadioBusyRef.current || !track.service || !track.serviceId) {
            return;
        }
        const activeServices: ServiceId[] = searchServices.length > 0
            ? searchServices
            : services.filter((s) => s.online).map((s) => s.id);
        const seedService = track.service;
        trackRadioBusyRef.current = true;
        try {
            let radioServices: ServiceId[] = activeServices.includes(seedService) ? [seedService] : activeServices;
            let res = await fetchTrackRadio({
                service: track.service,
                serviceId: track.serviceId,
                title: track.title,
                artist: track.artist,
                services: radioServices,
                limit: 20,
            });
            if (res.tracks.length === 0 && radioServices.length < activeServices.length) {
                radioServices = activeServices;
                res = await fetchTrackRadio({
                    service: track.service,
                    serviceId: track.serviceId,
                    title: track.title,
                    artist: track.artist,
                    services: radioServices,
                    limit: 20,
                });
            }
            const initialTracks = res.tracks.map(trackFromRead);
            if (initialTracks.length === 0) {
                showToast("Не удалось подобрать похожие треки");
                return;
            }
            const stream = createWaveStream(
                initialTracks,
                `track-radio:${track.service}:${track.serviceId}:${Date.now()}`,
                [track],
                {
                    onLowBuffer: (seenKeys) => {
                        if (trackRadioPrefetchRef.current || !track.service || !track.serviceId) {
                            return;
                        }
                        trackRadioPrefetchRef.current = true;
                        fetchTrackRadio({
                            service: track.service,
                            serviceId: track.serviceId,
                            title: track.title,
                            artist: track.artist,
                            services: radioServices,
                            exclude: seenKeys.slice(-40),
                            limit: 15,
                        })
                            .then((nextRes) => {
                                const nextTracks = nextRes.tracks.map(trackFromRead);
                                if (nextTracks.length > 0) {
                                    stream.appendTracks(nextTracks);
                                }
                            })
                            .catch(() => {})
                            .finally(() => {
                                trackRadioPrefetchRef.current = false;
                            });
                    },
                },
            );
            const first = stream.take(Math.min(5, initialTracks.length));
            if (first.length === 0) {
                showToast("Не удалось подобрать похожие треки");
                return;
            }
            if (player.currentTrack?.id === track.id) {
                player.playTrack(first[0], first, stream.canRepeat ? stream.take : undefined);
            } else {
                player.playTrack(track, [track, ...first], stream.canRepeat ? stream.take : undefined);
            }
            showToast(`Радио по треку «${track.title}»`);
        } catch (err) {
            showToast(err instanceof Error ? err.message : "Не удалось запустить радио по треку");
        } finally {
            trackRadioBusyRef.current = false;
        }
    }

    function openArtist(artist: ArtistRef) {
        navigate({ page: "artist", playlistId: null, query: "", searchFilter: "all", collection: null, artist });
    }

    function openArtistCollection(collection: SearchCollectionRef | null) {
        navigate({ ...route, page: "artist", collection });
    }

    async function handleNameSubmit(name: string) {
        const normalized = name.trim().toLocaleLowerCase("ru");
        const renamingId = nameModal?.mode === "rename" ? nameModal.playlist.id : null;
        const taken = playlists.find((playlist) =>
            playlist.kind !== "service"
            && playlist.id !== renamingId
            && playlist.name.trim().toLocaleLowerCase("ru") === normalized);
        if (taken) {
            throw new Error("Плейлист «" + taken.name + "» уже есть — придумайте другое название");
        }
        if (nameModal?.mode === "rename") {
            if (nameModal.playlist.kind === "user") {
                await renamePlaylist(nameModal.playlist.playlistId, name);
            }
            return;
        }
        const created = await createPlaylist(name, nameModal?.track);
        if (!nameModal?.track) {
            openPlaylist("user:" + created.id);
        }
    }

    async function handleDeletePlaylist(playlist: LibraryPlaylist) {
        if (playlist.kind !== "user") {
            return;
        }
        const isConfirmed = await confirmAction({
            title: "Удалить плейлист «" + playlist.name + "»?",
            text: playlist.tracksCount > 0
                ? "В нём " + trackCount(playlist.tracksCount) + ". Удалится только список — сами треки и избранное не пострадают."
                : "Плейлист пустой — удалится только название.",
            confirmText: "Удалить",
            danger: true,
            icon: "delete",
        });
        if (!isConfirmed) {
            return;
        }
        try {
            await deletePlaylist(playlist.playlistId);
            navigate({ page: "library", playlistId: null, query: "" }, true);
        } catch (err) {
            showToast(err instanceof Error ? err.message : "Не удалось удалить плейлист");
        }
    }

    async function loadServiceStatuses() {
        try {
            setServices(await fetchServices());
        } catch {
            setServices(defaultServices);
        } finally {
            setServicesReady(true);
        }
    }

    async function loadUploads() {
        try {
            setFiles(await fetchUploads());
        } catch {
            setFiles([]);
        }
    }

    function handleFileDeleted(file: UserFile) {
        dropTrim("local", String(file.id));
        if (currentTrack.service === "local" && currentTrack.serviceId === String(file.id)) {
            player.stop();
        }
    }

    function clearAccountState() {
        player.reset(demoTracks);
        clearLocalData();
        closeDialogs();
        setUser(null);
        setServices(defaultServices);
        setServicesReady(false);
        setFiles([]);
        setDisabledSearchServices([]);
        setWaveSeed(undefined);
        setIsWaveResumed(true);
        navigate(homeRoute, true);
    }

    const clearAccountStateRef = useRef(clearAccountState);
    useEffect(() => {
        clearAccountStateRef.current = clearAccountState;
    });

    useEffect(() => {
        return subscribeAuthExpired(() => {
            clearAccountStateRef.current();
        });
    }, []);

    useEffect(() => {
        if (loadUser() === null) {
            return;
        }

        refreshTokens().then((isValid) => {
            if (!isValid) {
                clearAccountStateRef.current();
                return;
            }
            fetchMe().then((me) => {
                if (me) {
                    setUser(me);
                }
            });
            loadServiceStatuses();
            loadUploads();
        });
    }, []);

    function handleLogin(newUser: User) {
        setUser(newUser);
        loadServiceStatuses();
        loadUploads();
    }

    async function handleLogout() {
        const isConfirmed = await confirmAction({
            title: "Выйти из аккаунта?",
            text: "Локальные данные сессии в этом браузере будут очищены. Данные в аккаунте и подключённые сервисы сохранятся.",
            confirmText: "Выйти",
            icon: "logout",
        });
        if (!isConfirmed) {
            return;
        }
        clearAccountState();
    }

    const searchServices = useMemo(
        () => services
            .filter((service) => service.linked && service.online && !disabledSearchServices.includes(service.id))
            .map((service) => service.id),
        [services, disabledSearchServices],
    );

    function toggleSearchService(id: ServiceId, solo = false) {
        if (solo) {
            const onlineIds = services
                .filter((service) => service.linked && service.online)
                .map((service) => service.id);
            const isAlreadySolo = searchServices.length === 1 && searchServices[0] === id;
            setDisabledSearchServices(
                isAlreadySolo ? [] : onlineIds.filter((item) => item !== id)
            );
            return;
        }
        setDisabledSearchServices((prev) =>
            prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
        );
    }

    if (user === null) {
        return <AuthPage onLogin={handleLogin}/>
    }

    return (
      <AppContext
          value={{
              user,
              services,
              servicesReady,
              searchServices,
              files,
              currentTrack,
              currentTrackId: player.currentTrack ? currentTrack.id : null,
              onServicesChange: setServices,
              onToggleSearchService: toggleSearchService,
              onFilesChange: setFiles,
              onFileDeleted: handleFileDeleted,
              onLogout: handleLogout,
              onSearch: setSearchQuery,
              onOpenSources: () => openOverlay("sources"),
              onPlayTrack: player.playTrack,
              onOpenArtist: openArtist,
              onStartTrackRadio: startTrackRadio,
          }}
      >
      <div className={["app", player.isPlaying ? "is-playing" : "", isMobile ? "is-mobile" : "", isMobile && isPlayerExpanded ? "player-expanded" : ""].filter(Boolean).join(" ")}>
          <div className="content">
              {!isMobile && <Navbar
                  playlists={playlists}
                  activePlaylistId={page === "library" ? openPlaylistId : null}
                  onOpenPlaylist={openPlaylist}
                  onCreatePlaylist={() => setNameModal({ mode: "create" })}
                  services={services}
                  onOpenSources={() => openOverlay("sources")}
                  page={page === "library" ? "library" : "home"}
                  onNavigate={(newPage) => {
                      navigate({ page: newPage, playlistId: null, query: "" });
                  }}
              />}
              <Suspense fallback={null}>
              {isMobile && isSourcesOpen ? (
                  <main className="main">
                      <Header
                          user={user}
                          services={services}
                          onLogout={handleLogout}
                          onSearch={(query) => {
                              if (query !== "") {
                                  setSearchQuery(query);
                              }
                          }}
                          onServicesChange={setServices}
                      />
                      <SourcesModal services={services} onUpdate={setServices} onClose={() => closeOverlay("sources")} asPage/>
                  </main>
              ) : page === "artist" && openArtistRef ? (
                  <ArtistPage
                      key={(openArtistRef.service ?? "name") + ":" + (openArtistRef.serviceId ?? openArtistRef.name)}
                      artist={openArtistRef}
                      selectedCollectionRef={searchCollection}
                      onSelectCollection={openArtistCollection}
                      onBack={() => {
                          if (window.history.length > 1) {
                              window.history.back();
                          } else {
                              navigate(homeRoute, true);
                          }
                      }}
                  />
              ) : page === "library" && searchQuery === "" ? (
                  <LibraryPage
                      playlists={playlists}
                      playlistErrors={serviceErrors}
                      isLoadingPlaylists={isLoadingPlaylists}
                      openPlaylistId={openPlaylistId}
                      onOpenPlaylist={openPlaylist}
                      onCreatePlaylist={() => setNameModal({ mode: "create" })}
                      onRenamePlaylist={(playlist) => setNameModal({ mode: "rename", playlist })}
                      onDeletePlaylist={handleDeletePlaylist}
                      onTogglePlaylistHidden={togglePlaylistHidden}
                      onEditFile={setEditingFile}
                  />
              ) : (
              <MainPage
                  wave={wave}
                  recentTracks={recentTracks}
                  continuePlaylists={continuePlaylists}
                  isLoadingContinue={Boolean(user) && (!servicesReady || isLoadingPlaylists)}
                  searchQuery={searchQuery}
                  searchFilter={searchFilter}
                  onSearchFilterChange={setSearchFilter}
                  searchCollection={searchCollection}
                  onOpenSearchCollection={openSearchCollection}
                  onOpenPlaylist={openPlaylist}
                  onPlayWave={playWave}
                  onRemoveRecent={(track) => {
                      removeFromHistory(track)
                          .then(() => refreshWave(true))
                          .catch(() => showToast("Не удалось удалить трек из недавних"));
                  }}
                  onOpenLibrary={() => navigate({ page: "library", playlistId: null, query: "" })}
              />
              )}
              </Suspense>
          </div>
          <Player
              key={currentTrack.id}
              track={currentTrack}
              isPlaceholder={isPlaceholderTrack}
              onPlayPlaceholder={wave.tracks.length > 0 ? () => playWave(wave.seed) : undefined}
              player={player}
              services={services}
              isQueueOpen={isQueueOpen}
              onToggleQueue={() => (isQueueOpen ? closeOverlay("queue") : openOverlay("queue"))}
              isMobile={isMobile}
              isExpanded={isPlayerExpanded || isSheetClosing}
              isOpening={isSheetOpening}
              isClosing={isSheetClosing}
              onExpand={() => openOverlay("player")}
              onCollapse={() => closeOverlay("player")}
          />
          {isMobile && <MobileTabBar active={mobileTab} onSelect={selectMobileTab}/>}
          {queueState !== "closed" && <QueuePanel player={player} isClosing={queueState === "closing"} onClose={() => closeOverlay("queue")}/>}

          {isSourcesOpen && !isMobile && (
              <Suspense fallback={null}>
                  <SourcesModal
                      services={services}
                      onUpdate={setServices}
                      onClose={() => closeOverlay("sources")}
                  />
              </Suspense>
          )}

          {trackToAdd && (
              <AddToPlaylistModal
                  track={trackToAdd}
                  playlists={playlists}
                  onCreateNew={(track) => setNameModal({ mode: "create", track })}
                  onClose={() => setTrackToAdd(null)}
              />
          )}

          <ConfirmModal/>
          <Toast/>
          {isLoggedIn && <ThemeDebug/>}

          {editingFile && (
              <Suspense fallback={null}>
                  <TrackEditModal
                      file={editingFile}
                      onSaved={(updated) => setFiles((list) => list.map((item) => (item.id === updated.id ? updated : item)))}
                      onClose={() => setEditingFile(null)}
                  />
              </Suspense>
          )}

          {nameModal && (
              <PlaylistNameModal
                  title={nameModal.mode === "rename" ? "Переименовать плейлист" : "Новый плейлист"}
                  submitText={nameModal.mode === "rename" ? "Сохранить" : "Создать"}
                  initialName={nameModal.mode === "rename" ? nameModal.playlist.name : ""}
                  note={nameModal.mode === "create" && nameModal.track ? "Трек «" + nameModal.track.title + "» сразу попадёт в новый плейлист." : undefined}
                  onSubmit={handleNameSubmit}
                  onClose={() => setNameModal(null)}
                  onCancel={() => {
                      const returnTrack = nameModal.mode === "create" ? nameModal.track : undefined;
                      setNameModal(null);
                      if (returnTrack) {
                          setTrackToAdd(returnTrack);
                      }
                  }}
              />
          )}
      </div>
      </AppContext>
    )
}

export default App
