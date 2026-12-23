import "@fontsource-variable/geologica/wght.css";
import "./styles/base.css";
import "./styles/home.css";
import "./styles/pages.css";
import "./styles/prices.css";
import "./styles/picks.css";
import { render } from "preact";
import { App } from "./app";
import { sourcesFile } from "./lib/data";
import { startRouter } from "./lib/route";
import { startTheme } from "./lib/theme";

startTheme();
// Safari на айфоне включает :active, только если страница слушает касания: без этого кнопки не отзываются на нажатие.
document.addEventListener("touchstart", () => {}, { passive: true });
startRouter();
sourcesFile.load();
render(<App />, document.getElementById("app")!);
