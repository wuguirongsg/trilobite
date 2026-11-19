import { writeText } from "@tauri-apps/plugin-clipboard-manager";
import {
  Check,
  Copy,
  Database,
  GitBranch,
  Info,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { useMemo, useState } from "react";
import { useT } from "../../i18n";
import { releaseChannel } from "../../lib/appVersion";
import {
  APP_FULL_NAME,
  APP_NAME,
  APP_VERSION_LABEL,
  APP_VERSION_PARTS,
  APP_VERSION_STRING,
} from "../../lib/branding";
import { SettingsTabHeader, SettingsTabShell } from "./SettingsTabLayout";

type CopyState = "idle" | "copied" | "error";

export function SettingsAboutTab() {
  const t = useT();
  const [copyState, setCopyState] = useState<CopyState>("idle");

  const versionLabel = APP_VERSION_LABEL;
  const channel = releaseChannel(APP_VERSION_STRING);
  const versionParts = t("settings.about.version_parts", {
    architecture: APP_VERSION_PARTS.architecture,
    product: APP_VERSION_PARTS.product,
    iteration: APP_VERSION_PARTS.iteration,
  });
  const diagnostics = useMemo(
    () =>
      [
        `${APP_NAME} (${APP_FULL_NAME}) ${versionLabel}`,
        `Version parts: architecture ${APP_VERSION_PARTS.architecture} / product ${APP_VERSION_PARTS.product} / iteration ${APP_VERSION_PARTS.iteration}`,
        `Platform: ${navigator.platform || "unknown"}`,
        `User agent: ${navigator.userAgent}`,
      ].join("\n"),
    [versionLabel],
  );

  async function copyDiagnostics() {
    try {
      await writeText(diagnostics);
      setCopyState("copied");
    } catch {
      setCopyState("error");
    }
    window.setTimeout(() => setCopyState("idle"), 1800);
  }

  const copyrightYear = new Date().getFullYear();

  return (
    <SettingsTabShell>
      <SettingsTabHeader
        title={t("settings.about.section_title")}
        description={t("settings.about.tagline")}
      />

      <div className="relative overflow-hidden rounded-3xl border border-primary/15 bg-gradient-to-br from-primary-container/70 via-surface-container-lowest to-secondary-container/35 px-6 py-7 shadow-sm sm:px-8">
        <div className="pointer-events-none absolute -right-12 -top-20 h-52 w-52 rounded-full border border-primary/10" />
        <div className="relative flex flex-col gap-5 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-4">
            <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-2xl bg-primary text-on-primary shadow-lg shadow-primary/15">
              <Sparkles size={24} />
            </div>
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-primary">
                {t("settings.about.eyebrow")}
              </div>
              <h2 className="mt-1 text-2xl font-semibold tracking-tight text-on-surface">
                {APP_NAME}
              </h2>
              <p className="mt-1 text-xs font-medium tracking-wide text-primary/80">
                {APP_FULL_NAME}
              </p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2 self-start rounded-full border border-primary/15 bg-surface/70 px-3 py-1.5 font-mono text-xs text-primary backdrop-blur-sm sm:self-center">
            {versionLabel}
            {channel && (
              <span className="rounded-full bg-primary/10 px-2 py-0.5 font-sans text-[10px] font-medium">
                {t(
                  channel === "preview"
                    ? "settings.about.channel_preview"
                    : "settings.about.channel_stable",
                )}
              </span>
            )}
          </div>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-3">
        <PrincipleCard
          icon={<Database size={17} />}
          title={t("settings.about.local_first_title")}
          description={t("settings.about.local_first_desc")}
        />
        <PrincipleCard
          icon={<GitBranch size={17} />}
          title={t("settings.about.open_format_title")}
          description={t("settings.about.open_format_desc")}
        />
        <PrincipleCard
          icon={<ShieldCheck size={17} />}
          title={t("settings.about.ai_control_title")}
          description={t("settings.about.ai_control_desc")}
        />
      </div>

      <div className="overflow-hidden rounded-2xl border border-outline-variant/20 bg-surface-container-lowest">
        <div className="border-b border-outline-variant/15 px-5 py-4">
          <h3 className="text-sm font-semibold text-on-surface">
            {t("settings.about.product_info")}
          </h3>
        </div>
        <div className="divide-y divide-outline-variant/12 px-5">
          <Row label={t("settings.about.version")} value={versionLabel} mono />
          <Row label={t("settings.about.version_parts_label")} value={versionParts} mono />
          <Row
            label={t("settings.about.tech_stack")}
            value="Tauri 2 · React 18 · Rust · Python 3.11+"
          />
          <Row
            label={t("settings.about.data_location")}
            value={t("settings.about.data_location_value")}
          />
          <Row
            label={t("settings.about.copyright")}
            value={t("settings.about.copyright_value", { year: copyrightYear })}
          />
        </div>
      </div>

      <div className="flex flex-col gap-4 rounded-2xl border border-outline-variant/20 bg-surface-container/35 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-start gap-3">
          <Info size={17} className="mt-0.5 shrink-0 text-primary" />
          <div>
            <div className="text-sm font-medium text-on-surface">
              {t("settings.about.diagnostics_title")}
            </div>
            <p className="mt-1 text-xs leading-5 text-on-surface-variant/60">
              {t("settings.about.diagnostics_hint")}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void copyDiagnostics()}
          className="inline-flex h-9 shrink-0 items-center justify-center gap-2 rounded-lg border border-outline-variant/25 bg-surface-container-lowest px-3 text-xs font-medium text-on-surface transition-colors hover:border-primary/30 hover:text-primary"
        >
          {copyState === "copied" ? <Check size={14} /> : <Copy size={14} />}
          {copyState === "copied"
            ? t("settings.about.diagnostics_copied")
            : copyState === "error"
              ? t("settings.about.diagnostics_failed")
              : t("settings.about.diagnostics_copy")}
        </button>
      </div>

      <p className="pb-2 text-center text-[11px] text-on-surface-variant/45">
        {t("settings.about.copyright_value", { year: copyrightYear })}
      </p>
    </SettingsTabShell>
  );
}

function PrincipleCard({
  icon,
  title,
  description,
}: {
  icon: React.ReactNode;
  title: string;
  description: string;
}) {
  return (
    <div className="rounded-2xl border border-outline-variant/18 bg-surface-container-lowest p-4">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
        {icon}
      </div>
      <div className="mt-3 text-sm font-semibold text-on-surface">{title}</div>
      <p className="mt-1.5 text-xs leading-5 text-on-surface-variant/60">{description}</p>
    </div>
  );
}

function Row({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="flex flex-col gap-1 py-3.5 sm:flex-row sm:items-start sm:gap-5">
      <span className="w-28 shrink-0 text-xs text-on-surface-variant/50">{label}</span>
      <span className={`flex-1 text-xs leading-5 text-on-surface ${mono ? "font-mono" : ""}`}>
        {value}
      </span>
    </div>
  );
}
