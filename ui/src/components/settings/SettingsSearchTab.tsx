import { useEffect, useState } from "react";
import {
  Check,
  ExternalLink,
  Eye,
  EyeOff,
  Image,
  KeyRound,
  Loader2,
  Search,
  Trash2,
} from "lucide-react";
import { api } from "../../lib/tauri";
import { useT, type I18nKey } from "../../i18n";

interface EngineDef {
  id: string;
  label: string;
  descKey: I18nKey;
  isFree: boolean;
  keyName: string | null;
  keyPlaceholder?: string;
  getKeyUrl?: string;
  extraField?: { name: string; labelKey: I18nKey; placeholder: string; descKey: I18nKey };
}

const ENGINES: EngineDef[] = [
  {
    id: "duckduckgo",
    label: "DuckDuckGo",
    descKey: "settings.search.engines.duckduckgo_desc",
    isFree: true,
    keyName: null,
  },
  {
    id: "baidu",
    label: "百度",
    descKey: "settings.search.engines.baidu_desc",
    isFree: true,
    keyName: null,
  },
  {
    id: "bing",
    label: "Bing",
    descKey: "settings.search.engines.bing_desc",
    isFree: false,
    keyName: "bing",
    keyPlaceholder: "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    getKeyUrl: "https://www.microsoft.com/en-us/bing/apis/bing-web-search-api",
  },
  {
    id: "google",
    label: "Google Custom Search",
    descKey: "settings.search.engines.google_desc",
    isFree: false,
    keyName: "google",
    keyPlaceholder: "AIzaSy...",
    getKeyUrl: "https://developers.google.com/custom-search/v1/introduction",
    extraField: {
      name: "google_cse_id",
      labelKey: "settings.search.engines.google_desc",
      placeholder: "xxxxxxxxxxxxxxxxx",
      descKey: "settings.search.google_cse_desc",
    },
  },
  {
    id: "tavily",
    label: "Tavily",
    descKey: "settings.search.engines.tavily_desc",
    isFree: false,
    keyName: "tavily",
    keyPlaceholder: "tvly-...",
    getKeyUrl: "https://app.tavily.com/",
  },
  {
    id: "serper",
    label: "Serper.dev",
    descKey: "settings.search.engines.serper_desc",
    isFree: false,
    keyName: "serper",
    keyPlaceholder: "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    getKeyUrl: "https://serper.dev/",
  },
];

function KeyRow({ engine, onSaved }: { engine: { id: string; keyName: string | null; keyPlaceholder?: string }; onSaved?: () => void }) {
  const t = useT();
  const [key, setKey] = useState("");
  const [show, setShow] = useState(false);
  const [hasKey, setHasKey] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedOk, setSavedOk] = useState(false);

  useEffect(() => {
    if (engine.keyName) {
      api.hasApiKey(`search_${engine.keyName}`).then(setHasKey).catch(() => {});
    }
  }, [engine.keyName]);

  if (!engine.keyName) return null;

  const providerKey = `search_${engine.keyName}`;

  const save = async () => {
    if (!key.trim()) return;
    setSaving(true);
    try {
      await api.setApiKey(providerKey, key.trim());
      setHasKey(true);
      setKey("");
      setSavedOk(true);
      setTimeout(() => setSavedOk(false), 2000);
      onSaved?.();
    } catch {
      // ignore
    } finally {
      setSaving(false);
    }
  };

  const del = async () => {
    await api.deleteApiKey(providerKey).catch(() => {});
    setHasKey(false);
    onSaved?.();
  };

  return (
    <div className="flex items-center gap-2 mt-2">
      <div className="relative flex-1">
        <input
          type={show ? "text" : "password"}
          value={key}
          onChange={(e) => setKey(e.target.value)}
          placeholder={hasKey ? t("settings.search.placeholder_saved") : engine.keyPlaceholder}
          className="w-full px-3 py-1.5 pr-9 text-xs rounded-lg border border-outline-variant bg-surface-container text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none focus:ring-1 focus:ring-primary/40"
          onKeyDown={(e) => e.key === "Enter" && save()}
        />
        <button
          type="button"
          onClick={() => setShow(!show)}
          className="absolute right-2.5 top-1/2 -translate-y-1/2 text-on-surface-variant/50 hover:text-on-surface"
        >
          {show ? <EyeOff size={13} /> : <Eye size={13} />}
        </button>
      </div>

      <button
        onClick={save}
        disabled={saving || !key.trim()}
        className="flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs bg-primary/10 text-primary hover:bg-primary/20 disabled:opacity-40 transition-colors"
      >
        {saving ? <Loader2 size={12} className="animate-spin" /> : savedOk ? <Check size={12} /> : <KeyRound size={12} />}
        {savedOk ? t("settings.search.key_saved") : t("settings.search.save_key")}
      </button>

      {hasKey && (
        <button
          onClick={del}
          className="p-1.5 rounded-lg text-error/70 hover:text-error hover:bg-error/10 transition-colors"
          title={t("settings.search.delete_key")}
        >
          <Trash2 size={13} />
        </button>
      )}

      {hasKey && !saving && (
        <span className="text-xs text-success flex items-center gap-1">
          <Check size={11} /> {t("settings.search.configured")}
        </span>
      )}
    </div>
  );
}

export function SettingsSearchTab() {
  const t = useT();
  const [engine, setEngine] = useState("duckduckgo");
  const [googleCseId, setGoogleCseId] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedOk, setSavedOk] = useState(false);

  useEffect(() => {
    api.getSearchConfig().then((cfg) => {
      setEngine(cfg.engine);
      setGoogleCseId(cfg.google_cse_id ?? "");
    }).catch(() => {});
  }, []);

  const save = async () => {
    setSaving(true);
    try {
      await api.setSearchConfig(engine, googleCseId);
      setSavedOk(true);
      setTimeout(() => setSavedOk(false), 2000);
    } catch {
      // ignore
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-sm font-semibold text-on-surface">{t("settings.search.title")}</h2>
        <p className="mt-1 text-xs text-on-surface-variant">
          {t("settings.search.subtitle")}
        </p>
      </div>

      <div className="space-y-2">
        <label className="text-xs font-medium text-on-surface-variant">{t("settings.search.select_label")}</label>
        <div className="grid grid-cols-2 gap-2">
          {ENGINES.map((eng) => {
            const isSelected = engine === eng.id;
            return (
              <button
                key={eng.id}
                onClick={() => setEngine(eng.id)}
                className={`flex items-start gap-2.5 p-3 rounded-xl border text-left transition-all ${
                  isSelected
                    ? "border-primary bg-primary/5 shadow-sm"
                    : "border-outline-variant hover:border-outline hover:bg-surface-container"
                }`}
              >
                <Search size={14} className={isSelected ? "text-primary mt-0.5" : "text-on-surface-variant/50 mt-0.5"} />
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className={`text-xs font-medium ${isSelected ? "text-primary" : "text-on-surface"}`}>
                      {eng.label}
                    </span>
                    {eng.isFree && (
                      <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-success/10 text-success font-medium">
                        {t("settings.search.free_badge")}
                      </span>
                    )}
                    {isSelected && (
                      <span className="ml-auto text-[10px] px-1.5 py-0.5 rounded-full bg-primary/15 text-primary font-medium">
                        {t("settings.search.active_badge")}
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-[11px] text-on-surface-variant leading-snug line-clamp-2">
                    {t(eng.descKey)}
                  </p>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      <button
        onClick={save}
        disabled={saving}
        className="flex items-center gap-1.5 px-4 py-2 rounded-lg text-xs bg-primary text-on-primary hover:bg-primary/90 disabled:opacity-50 transition-colors"
      >
        {saving ? <Loader2 size={12} className="animate-spin" /> : savedOk ? <Check size={12} /> : null}
        {savedOk ? t("settings.search.saved") : t("settings.search.save_engine")}
      </button>

      <div className="space-y-4 pt-2 border-t border-outline-variant">
        <div>
          <h3 className="text-xs font-semibold text-on-surface">{t("settings.search.key_section_title")}</h3>
          <p className="mt-0.5 text-[11px] text-on-surface-variant">
            {t("settings.search.key_section_desc")}
          </p>
        </div>

        {ENGINES.filter((e) => e.keyName).map((eng) => (
          <div key={eng.id} className="space-y-1">
            <div className="flex items-center gap-2">
              <span className="text-xs font-medium text-on-surface">{eng.label}</span>
              {eng.getKeyUrl && (
                <a
                  href={eng.getKeyUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-0.5 text-[11px] text-primary/70 hover:text-primary transition-colors"
                >
                  {t("settings.search.get_key")} <ExternalLink size={10} />
                </a>
              )}
            </div>

            <KeyRow engine={eng} />

            {eng.extraField && (
              <div className="mt-2">
                <label className="text-[11px] text-on-surface-variant">
                  {/* Google CSE ID label - hardcoded as it's a product name */}
                  搜索引擎 ID (CSE ID)
                </label>
                <input
                  type="text"
                  value={googleCseId}
                  onChange={(e) => setGoogleCseId(e.target.value)}
                  placeholder={eng.extraField.placeholder}
                  className="mt-1 w-full px-3 py-1.5 text-xs rounded-lg border border-outline-variant bg-surface-container text-on-surface placeholder:text-on-surface-variant/40 focus:outline-none focus:ring-1 focus:ring-primary/40"
                />
                <p className="mt-0.5 text-[10px] text-on-surface-variant">
                  {t("settings.search.google_cse_desc").split("Google Programmable Search")[0]}
                  <a href="https://programmablesearchengine.google.com/" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
                    Google Programmable Search
                  </a>
                  {t("settings.search.google_cse_desc").split("Google Programmable Search")[1]}
                </p>
              </div>
            )}
          </div>
        ))}

        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <span className="text-xs font-medium text-on-surface">{t("settings.search.github_token")}</span>
            <a
              href="https://github.com/settings/tokens"
              target="_blank"
              rel="noopener noreferrer"
              className="flex items-center gap-0.5 text-[11px] text-primary/70 hover:text-primary transition-colors"
            >
              {t("settings.search.get_token")} <ExternalLink size={10} />
            </a>
          </div>
          <p className="text-[11px] text-on-surface-variant">
            {t("settings.search.github_token_desc")}
          </p>
          <KeyRow
            engine={{
              id: "github",
              keyName: "github",
              keyPlaceholder: "github_pat_...",
            }}
          />
        </div>
      </div>

      {/* 图片库 API Key 配置 */}
      <div className="space-y-4 pt-2 border-t border-outline-variant">
        <div>
          <div className="flex items-center gap-1.5">
            <Image size={13} className="text-on-surface-variant" />
            <h3 className="text-xs font-semibold text-on-surface">{t("settings.search.image_section_title")}</h3>
          </div>
          <p className="mt-0.5 text-[11px] text-on-surface-variant">
            {t("settings.search.image_section_desc")}
          </p>
        </div>

        {[
          {
            id: "unsplash",
            label: "Unsplash",
            placeholder: "Client-ID ...",
            desc: t("settings.search.image_unsplash_desc"),
            url: "https://unsplash.com/developers",
          },
          {
            id: "pexels",
            label: "Pexels",
            placeholder: "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
            desc: t("settings.search.image_pexels_desc"),
            url: "https://www.pexels.com/api/",
          },
          {
            id: "pixabay",
            label: "Pixabay",
            placeholder: "xxxxxxx-xxxxxxxxxxxxxxxxxxxxxxxx",
            desc: t("settings.search.image_pixabay_desc"),
            url: "https://pixabay.com/api/docs/",
          },
        ].map((lib) => (
          <div key={lib.id} className="space-y-1">
            <div className="flex items-center gap-2">
              <span className="text-xs font-medium text-on-surface">{lib.label}</span>
              <span className="text-[10px] px-1.5 py-0.5 rounded-full bg-success/10 text-success font-medium">
                {t("settings.search.free_badge")}
              </span>
              <a
                href={lib.url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-0.5 text-[11px] text-primary/70 hover:text-primary transition-colors"
              >
                {t("settings.search.get_key")} <ExternalLink size={10} />
              </a>
            </div>
            <p className="text-[11px] text-on-surface-variant">{lib.desc}</p>
            <KeyRow engine={{ id: lib.id, keyName: lib.id, keyPlaceholder: lib.placeholder }} />
          </div>
        ))}
      </div>
    </div>
  );
}
