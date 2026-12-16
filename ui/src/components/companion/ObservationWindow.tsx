import { useCallback } from "react";
import { ObservationPanel } from "./ObservationPanel";
import { useObservationControl } from "../../lib/observation/control";

const ready = async () => {};
const active = () => {};

export default function ObservationWindow() {
  const open = useCallback(ready, []);
  const monitoring = useObservationControl(open, "preview");
  return <main className="flex h-screen flex-col bg-surface text-on-surface">
    <ObservationPanel visible onActive={active} command={monitoring.command} automatic compact />
  </main>;
}
