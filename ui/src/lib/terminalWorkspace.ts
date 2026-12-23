import { invoke } from "@tauri-apps/api/core";

export function openTerminalWorkspace(): Promise<void> {
  return invoke("open_terminal_workspace");
}
