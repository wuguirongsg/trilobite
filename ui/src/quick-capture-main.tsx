import React from "react";
import ReactDOM from "react-dom/client";
import QuickCaptureWindow from "./QuickCaptureWindow";
import "./stores/themeStore";
import "./App.css";

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <QuickCaptureWindow />
  </React.StrictMode>
);
