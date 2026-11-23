import { useEffect } from "react";
import {
  Mic,
  Archive,
  BookOpen,
  Brain,
  BrainCircuit,
  GitBranch,
  History,
  Info,
  Palette,
  Search,
  Zap,
  Beaker,
  Download,
  Sparkles,
  Wrench,
  Plug,
  CalendarClock,
} from "lucide-react";
import { useUiStore } from "../stores/uiStore";
import { useT, type I18nKey } from "../i18n";
import { SettingsLlmTab } from "./settings/SettingsLlmTab";
import { SettingsGitTab } from "./settings/SettingsGitTab";
import { SettingsAppearanceTab } from "./settings/SettingsAppearanceTab";
import { SettingsAboutTab } from "./settings/SettingsAboutTab";
import { SettingsSearchTab } from "./settings/SettingsSearchTab";
import { SettingsKnowledgeTab } from "./settings/SettingsKnowledgeTab";
import { SettingsScienceTab } from "./settings/SettingsScienceTab";
import { SettingsSolversTab } from "./settings/SettingsSolversTab";
import { SettingsSkillsTab } from "./settings/SettingsSkillsTab";
import { SettingsMemoryTab } from "./settings/SettingsMemoryTab";
import { SettingsToolsTab } from "./settings/SettingsToolsTab";
import { SettingsRuntimeTab } from "./settings/SettingsRuntimeTab";
import { SettingsArchivedTab } from "./settings/SettingsArchivedTab";
import { SettingsMcpTab } from "./settings/SettingsMcpTab";
import { EventMemorySection } from "./settings/EventMemorySection";

import { SettingsVoiceTab } from "./settings/SettingsVoiceTab";
import { SettingsScheduleTab } from "./settings/SettingsScheduleTab";

type TabId = "voice" | "schedule" | "llm" | "runtime" | "git" | "search" | "knowledge" | "science" | "solvers" | "skills" | "memory" | "events" | "archived" | "tools" | "mcp" | "appearance" | "about";

const TABS: { id: TabId; i18nKey: I18nKey; icon: React.ReactNode }[] = [
  { id: "llm", i18nKey: "settings.tabs.llm", icon: <Zap size={14} /> },
  { id: "voice", i18nKey: "settings.tabs.voice", icon: <Mic size={14} /> },
  { id: "schedule", i18nKey: "settings.tabs.schedule", icon: <CalendarClock size={14} /> },
  { id: "runtime", i18nKey: "settings.tabs.runtime", icon: <Download size={14} /> },
  { id: "git", i18nKey: "settings.tabs.git", icon: <GitBranch size={14} /> },
  { id: "search", i18nKey: "settings.tabs.search", icon: <Search size={14} /> },
  { id: "knowledge", i18nKey: "settings.tabs.knowledge", icon: <BookOpen size={14} /> },
  { id: "science", i18nKey: "settings.tabs.science", icon: <Beaker size={14} /> },
  { id: "solvers", i18nKey: "settings.tabs.solvers", icon: <BrainCircuit size={14} /> },
  { id: "skills", i18nKey: "settings.tabs.skills", icon: <Sparkles size={14} /> },
  { id: "memory", i18nKey: "settings.tabs.memory", icon: <Brain size={14} /> },
  { id: "events", i18nKey: "settings.tabs.events", icon: <History size={14} /> },
  { id: "archived", i18nKey: "settings.tabs.archived", icon: <Archive size={14} /> },
  { id: "tools", i18nKey: "settings.tabs.tools", icon: <Wrench size={14} /> },
  { id: "mcp", i18nKey: "settings.tabs.mcp", icon: <Plug size={14} /> },
  { id: "appearance", i18nKey: "settings.tabs.appearance", icon: <Palette size={14} /> },
  { id: "about", i18nKey: "settings.tabs.about", icon: <Info size={14} /> },
];

function readTabFromUrl(): TabId {
  const params = new URLSearchParams(window.location.search);
  const v = params.get("tab");
  if (v && TABS.find((t) => t.id === v)) return v as TabId;
  return "llm";
}

export default function SettingsPage() {
  const t = useT();
  const active = useUiStore((state) => state.settingsTab) as TabId;
  const setActive = useUiStore((state) => state.setSettingsTab);

  useEffect(() => {
    if (!TABS.some((tab) => tab.id === active)) {
      setActive("llm");
    }
  }, [active, setActive]);

  useEffect(() => {
    const fromUrl = readTabFromUrl();
    if (fromUrl !== "llm" && useUiStore.getState().settingsTab === "llm") {
      setActive(fromUrl);
    }
  }, [setActive]);

  useEffect(() => {
    if (!TABS.some((tab) => tab.id === active)) return;
    const url = new URL(window.location.href);
    if (active === "llm") {
      url.searchParams.delete("tab");
    } else {
      url.searchParams.set("tab", active);
    }
    window.history.replaceState({}, "", url.toString());
  }, [active]);

  return (
    <div className="settings-page flex flex-col h-full bg-background">
      <div className="flex-1 overflow-y-auto">
        <div className="max-w-[1080px] mx-auto px-8 py-8 flex gap-7">
          <nav className="w-44 flex-shrink-0 space-y-1 sticky top-0 self-start">
            <h2 className="text-base font-bold text-on-surface mb-4">
              {t("settings.title")}
            </h2>
            {TABS.map((tab) => {
              const isActive = active === tab.id;
              return (
                <button
                  key={tab.id}
                  onClick={() => setActive(tab.id)}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-md border-l-2 text-xs font-medium transition-colors text-left ${
                    isActive
                      ? "bg-primary/10 text-primary border-primary"
                      : "border-transparent text-on-surface-variant hover:bg-surface-container hover:text-on-surface"
                  }`}
                >
                  <span className={isActive ? "text-primary" : "text-on-surface-variant/50"}>
                    {tab.icon}
                  </span>
                  {t(tab.i18nKey)}
                </button>
              );
            })}
          </nav>

          <div className="flex-1 min-w-0">
            {active === "llm" && <SettingsLlmTab />}
            {active === "voice" && <SettingsVoiceTab />}
            {active === "schedule" && <SettingsScheduleTab />}
            {active === "runtime" && <SettingsRuntimeTab />}
            {active === "git" && <SettingsGitTab />}
            {active === "search" && <SettingsSearchTab />}
            {active === "knowledge" && <SettingsKnowledgeTab />}
            {active === "science" && <SettingsScienceTab />}
            {active === "solvers" && <SettingsSolversTab />}
            {active === "skills" && <SettingsSkillsTab />}
            {active === "memory" && <SettingsMemoryTab />}
            {active === "events" && <EventMemorySection />}
            {active === "archived" && <SettingsArchivedTab />}
            {active === "tools" && <SettingsToolsTab />}
            {active === "mcp" && <SettingsMcpTab />}
            {active === "appearance" && <SettingsAppearanceTab />}
            {active === "about" && <SettingsAboutTab />}
          </div>
        </div>
      </div>
    </div>
  );
}
