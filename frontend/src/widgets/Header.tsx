import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import type { Service, User } from "../shared/types.ts";
import { useAppContext } from "../shared/AppContext.tsx";
import SearchIcon from "../shared/icons/search.svg?react";
import CloseIcon from "../shared/icons/close.svg?react";
import LogoutIcon from "../shared/icons/logout.svg?react";
import { useIsMobile } from "../shared/useIsMobile.ts";

type HeaderProps = {
    user: User
    services: Service[]
    onLogout: () => void
    onSearch: (query: string) => void
    searchQuery?: string
    onServicesChange?: (services: Service[]) => void
}

function Header({ user, services, onLogout, onSearch, searchQuery = "" }: HeaderProps) {
    const isMobile = useIsMobile();
    const { searchServices, onToggleSearchService } = useAppContext();
    const [query, setQuery] = useState(searchQuery);
    const [prevSearchQuery, setPrevSearchQuery] = useState(searchQuery);
    if (prevSearchQuery !== searchQuery) {
        setPrevSearchQuery(searchQuery);
        setQuery(searchQuery);
    }
    const [isMenuOpen, setIsMenuOpen] = useState(false);
    const [isClosing, setIsClosing] = useState(false);
    const menuRef = useRef<HTMLDivElement>(null);
    const closeTimer = useRef<number | undefined>(undefined);

    const letter = user.name[0].toUpperCase();
    const searchableServices = services.filter((service) => service.linked && service.online);

    function isSearchEnabled(service: Service) {
        return searchServices.includes(service.id);
    }

    function getTagTitle(service: Service) {
        return (isSearchEnabled(service) ? "Исключить из поиска: " : "Искать в ")
            + service.name
            + (isMobile ? "" : " (Shift+клик — только этот)");
    }

    function clearSearch() {
        setQuery("");
        onSearch("");
    }

    function handleSearch(event: FormEvent) {
        event.preventDefault();
        if (query.trim() !== "") {
            onSearch(query.trim());
        }
    }

    function openMenu() {
        clearTimeout(closeTimer.current);
        setIsClosing(false);
        setIsMenuOpen(true);
    }

    function closeMenu() {
        setIsClosing(true);
        clearTimeout(closeTimer.current);
        closeTimer.current = setTimeout(() => {
            setIsMenuOpen(false);
            setIsClosing(false);
        }, 200);
    }

    function toggleMenu() {
        if (isMenuOpen && !isClosing) {
            closeMenu();
        } else {
            openMenu();
        }
    }

    useEffect(() => {
        if (!isMenuOpen) {
            return;
        }

        function handleClick(event: MouseEvent) {
            if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
                closeMenu();
            }
        }

        function handleKey(event: KeyboardEvent) {
            if (event.key === "Escape") {
                closeMenu();
            }
        }

        document.addEventListener("mousedown", handleClick);
        document.addEventListener("keydown", handleKey);

        return () => {
            document.removeEventListener("mousedown", handleClick);
            document.removeEventListener("keydown", handleKey);
        };
    }, [isMenuOpen]);

    const serviceTags = (
        <span className="tags">
            {searchableServices.map((service) => (
                <button
                    key={service.id}
                    type="button"
                    className={
                        "tag tag-button"
                        + (isSearchEnabled(service) ? " active" : "")
                    }
                    title={getTagTitle(service)}
                    onClick={(event) => onToggleSearchService(service.id, event.shiftKey)}
                >
                    {service.code}
                </button>
            ))}
        </span>
    );

    return (
        <header className="header">
            <form className="search" role="search" onSubmit={handleSearch}>
                <SearchIcon/>
                <input
                    type="search"
                    placeholder={isMobile ? "Трек, альбом или плейлист" : "Трек, альбом, плейлист или исполнитель"}
                    aria-label="Поиск по всем сервисам"
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                />
                {query !== "" && (
                    <button type="button" className="search-clear" title="Очистить" onClick={clearSearch}>
                        <CloseIcon/>
                    </button>
                )}
                {!isMobile && serviceTags}
            </form>

            <div className="profile-menu" ref={menuRef}>
                <button className="profile" title="Профиль" onClick={toggleMenu}>
                    {letter}
                </button>

                {isMenuOpen && (
                    <div className={isClosing ? "profile-popup closing" : "profile-popup"}>
                        <div className="profile-info">
                            <span className="profile">{letter}</span>
                            <div className="profile-text">
                                <span className="profile-name">{user.name}</span>
                                <span className="profile-email">{user.email}</span>
                            </div>
                        </div>

                        <button className="button accent profile-logout" onClick={onLogout}>
                            <LogoutIcon/>
                            Выйти из аккаунта
                        </button>
                    </div>
                )}
            </div>
            {isMobile && searchQuery !== "" && searchableServices.length > 0 && (
                <div className="source-chips" role="group" aria-label="Где искать">
                    {searchableServices.map((service) => (
                        <label
                            key={service.id}
                            className="source-chip"
                            title={getTagTitle(service)}
                        >
                            <input
                                type="checkbox"
                                checked={isSearchEnabled(service)}
                                onChange={() => onToggleSearchService(service.id)}
                            />
                            <span className="source-chip-box" aria-hidden="true">
                                <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                                    <path d="M5 12.5l4.5 4.5L19 7.5"/>
                                </svg>
                            </span>
                            {service.name}
                        </label>
                    ))}
                </div>
            )}
        </header>
    )
}

export default Header
