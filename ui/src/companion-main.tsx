import React from "react";
import { installUiLogging } from "./lib/uiLogger";
import ReactDOM from "react-dom/client";
import CompanionWindow from "./CompanionWindow";
import "./stores/themeStore";
import "./App.css";

installUiLogging();

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <CompanionWindow />
  </React.StrictMode>,
);
