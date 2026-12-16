import React from "react";
import { installUiLogging } from "./lib/uiLogger";
import ReactDOM from "react-dom/client";
import CompanionWindow from "./CompanionWindow";
import VoiceResultWindow from "./components/companion/VoiceResultWindow";
import ObservationWindow from "./components/companion/ObservationWindow";
import "./stores/themeStore";
import "./App.css";

installUiLogging();

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    {new URLSearchParams(window.location.search).get("surface") === "voice-results"
      ? <VoiceResultWindow /> : new URLSearchParams(window.location.search).get("surface") === "observation-preview"
        ? <ObservationWindow /> : <CompanionWindow />}
  </React.StrictMode>,
);
