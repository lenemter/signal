import type { CSSProperties } from "react";
import WaveArt from "../entities/WaveArt.tsx";
import type { DailyWave } from "../shared/usePlaylists.ts";
import { useWaveMood, waveCssVariables, WAVE_TIMES } from "../shared/waveTheme.ts";
import PlayIcon from "../shared/icons/play.svg?react";

type WaveOfDayProps = {
    wave: DailyWave
    onPlayWave: (seed: string) => void
}

function WaveOfDay({ wave, onPlayWave }: WaveOfDayProps) {
    const { style, time } = useWaveMood();
    const timeInfo = WAVE_TIMES[time];

    const isEmpty = wave.tracks.length === 0;

    return (
        <div className="hero-wrap">
            <section className={"hero wave-" + style + " wave-" + time} style={waveCssVariables(style, time) as CSSProperties}>
                <WaveArt style={style} time={time}/>

                <div className="hero-info">
                    <div className="hero-text">
                        <h1>{timeInfo.title}</h1>
                        <p>{wave.description}</p>

                        <div className="hero-buttons">
                            <button className="button hero-play" disabled={isEmpty} onClick={() => onPlayWave(wave.seed)}>
                                <PlayIcon width={18} height={18}/>
                                <span className="hero-play-long">Слушать волну</span>
                                <span className="hero-play-short">Слушать</span>
                            </button>
                        </div>
                    </div>
                </div>
            </section>
        </div>
    )
}

export default WaveOfDay
