import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { installUiLogging } from "./lib/uiLogger";
import { bootstrapOptionalFonts } from "./lib/optionalFonts";
import "./stores/themeStore";

installUiLogging();
// 恢复用户此前按需启用的可选字体（失败静默回退到默认字体栈）。
bootstrapOptionalFonts();

ReactDOM.createRoot(document.getElementById("root") as HTMLElement).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
);
