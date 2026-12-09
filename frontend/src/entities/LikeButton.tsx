import { setTrackLiked, useIsTrackLiked } from "../shared/favorites.ts";
import type { Track } from "../shared/types.ts";
import HeartIcon from "../shared/icons/heart.svg?react";
import HeartFilledIcon from "../shared/icons/heart-filled.svg?react";

function LikeButton({ track }: { track: Track }) {
    const isLiked = useIsTrackLiked(track);

    return (
        <button
            className={isLiked ? "icon-button liked" : "icon-button"}
            title={isLiked ? "Убрать из избранного" : "В избранное"}
            onClick={(event) => {
                event.stopPropagation();
                setTrackLiked(track, !isLiked).catch(() => {});
            }}
        >
            {isLiked ? <HeartFilledIcon/> : <HeartIcon/>}
        </button>
    )
}

export default LikeButton
