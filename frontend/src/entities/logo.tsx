import LogoMark from "../shared/images/logo.svg?react";
import logoDark from "../shared/images/logo-dark.svg";

type LogoProps = {
    dark?: boolean
}

function Logo({ dark = false }: LogoProps) {
    return (
        <a className={dark ? "logo dark" : "logo"} href="#">
            {dark ? <img src={logoDark} alt="logo"/> : <LogoMark className="logo-mark" role="img" aria-label="logo"/>}
            <div>
                <h1>СИГНАЛ</h1>
                <p>вся музыка в одном эфире</p>
            </div>
        </a>
    )
}

export default Logo
