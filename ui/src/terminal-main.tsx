import ReactDOM from "react-dom/client";
import TerminalWindow from "@trilobite/terminal-ui";

// Session-owned resources must not be mounted twice by development StrictMode.
// The terminal service additionally reconciles/disposes sessions on navigation.
ReactDOM.createRoot(document.getElementById("root")!).render(<TerminalWindow />);
