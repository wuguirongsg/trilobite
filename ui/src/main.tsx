import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { installUiLogging } from "./lib/uiLogger";
import "./stores/themeStore";

installUiLogging();

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
