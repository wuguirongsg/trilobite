import React from "react";
import ReactDOM from "react-dom/client";
import BrowserWorkspace from "./components/browser/BrowserWorkspace";
import "./stores/themeStore";
import "./App.css";

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode><BrowserWorkspace /></React.StrictMode>,
);
