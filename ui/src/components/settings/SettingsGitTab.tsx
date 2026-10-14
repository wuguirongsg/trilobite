import { useEffect, useState } from "react";
import {
  ArrowDown,
  GitBranch,
  Key,
  Loader2,
  RefreshCw,
  Save,
  Send,
  Shield,
} from "lucide-react";
import { api } from "../../lib/tauri";
import { useT } from "../../i18n";
import { useUiStore } from "../../stores/uiStore";
import { useWorkspaceProjectId } from "../../lib/workspaceProject";
import { ProjectSwitcher } from "../sidebar/ProjectSwitcher";

type CredKind = "https_token" | "https_userpass" | "ssh_key" | "ssh_agent" | "";

function stripRemoteUrlUserinfo(remoteUrl: string) {
  const schemeEnd = remoteUrl.indexOf("://");
  if (schemeEnd < 0) return remoteUrl;
  const protocol = remoteUrl.slice(0, schemeEnd);
  if (protocol !== "http" && protocol !== "https") return remoteUrl;

  const restStart = schemeEnd + 3;
  const rest = remoteUrl.slice(restStart);
  const authorityEnd = rest.search(/[/?#]/);
  const authorityLength = authorityEnd < 0 ? rest.length : authorityEnd;
  const authority = rest.slice(0, authorityLength);
  const at = authority.lastIndexOf("@");
  if (at < 0) return remoteUrl;

  return `${remoteUrl.slice(0, restStart)}${authority.slice(at + 1)}${rest.slice(authorityLength)}`;
}

export function SettingsGitTab() {
  const t = useT();
  const projectId = useWorkspaceProjectId();
  return (
    <section className="space-y-6">
      <div className="relative z-10 max-w-sm"><ProjectSwitcher /></div>
      <p className="text-xs text-on-surface-variant">{t("settings.git_section.project_scope_hint")}</p>
      {projectId ? <ProjectGitSettings key={projectId} projectId={projectId} /> : (
        <p className="text-sm text-on-surface-variant">{t("workspace_fs.unbound_title")}</p>
      )}
    </section>
  );
}

function ProjectGitSettings({ projectId }: { projectId: string }) {
  const t = useT();
  const { gitStatus, refreshGitStatus, refreshRemoteStatus } = useUiStore();

  const [remoteUrl, setRemoteUrl] = useState("");
  const [remoteName, setRemoteName] = useState("origin");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [remoteDirty, setRemoteDirty] = useState(false);
  const [branch, setBranch] = useState("main");
  const [savingRemote, setSavingRemote] = useState(false);
  const [remoteSaved, setRemoteSaved] = useState(false);

  const [credKind, setCredKind] = useState<CredKind>("");
  const [httpsToken, setHttpsToken] = useState("");
  const [httpsUsername, setHttpsUsername] = useState("");
  const [httpsPassword, setHttpsPassword] = useState("");
  const [savingCred, setSavingCred] = useState(false);
  const [credSaved, setCredSaved] = useState(false);
  const [savedCredKind, setSavedCredKind] = useState<CredKind>("");
  const [credDirty, setCredDirty] = useState(false);

  const [pushing, setPushing] = useState(false);
  const [pushMsg, setPushMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.gitListRemotes(projectId), api.gitGetSyncConfig(projectId)])
      .then(async ([remotes, config]) => {
        if (cancelled) return;
        setRemoteName(config.remote);
        setBranch(config.branch);
        const remote = remotes.find((r) => r.name === config.remote);
        setRemoteUrl(remote ? stripRemoteUrlUserinfo(remote.url) : "");
        const kind = remote ? await api.gitGetCredKind(projectId) : "";
        if (cancelled) return;
        const loadedKind = (kind || "") as CredKind;
        setCredKind(loadedKind);
        setSavedCredKind(loadedKind);
      })
      .catch((e) => {
        if (!cancelled) setLoadError(String(e));
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [projectId]);

  async function handleSaveRemote() {
    setSavingRemote(true);
    const cleanRemoteUrl = stripRemoteUrlUserinfo(remoteUrl.trim());
    setRemoteUrl(cleanRemoteUrl);
    try {
      await api.gitSetSyncConfig(projectId, remoteName, branch);
      await api.gitSetRemote(remoteName, cleanRemoteUrl, projectId);
      await refreshRemoteStatus();
      setRemoteDirty(false);
      const kind = await api.gitGetCredKind(projectId);
      setSavedCredKind((kind || "") as CredKind);
      setCredKind((kind || "") as CredKind);
      setHttpsToken("");
      setHttpsUsername("");
      setHttpsPassword("");
      setCredDirty(false);
      setRemoteSaved(true);
      setTimeout(() => setRemoteSaved(false), 2000);
    } catch (e) {
      setPushMsg({ ok: false, text: t("settings.git_section.remote_save_error", { error: String(e) }) });
      setTimeout(() => setPushMsg(null), 4000);
    } finally {
      setSavingRemote(false);
    }
  }

  function credentialInputReady() {
    if (credKind === "https_token") return httpsToken.trim().length > 0;
    if (credKind === "https_userpass") {
      return httpsUsername.trim().length > 0 && httpsPassword.length > 0;
    }
    return false;
  }

  function isHttpsCredKind(kind: CredKind) {
    return kind === "https_token" || kind === "https_userpass";
  }

  async function saveCredential(showSuccess: boolean) {
    if (!credKind) throw new Error(t("settings.git_section.err_no_cred_kind"));
    if (!credentialInputReady()) throw new Error(t("settings.git_section.err_cred_incomplete"));

    if (credKind === "https_token") {
      await api.gitSetCred("https_token", httpsToken.trim(), projectId);
    } else if (credKind === "https_userpass") {
      await api.gitSetCred("https_userpass", `${httpsUsername.trim()}\n${httpsPassword}`, projectId);
    }

    setSavedCredKind(credKind);
    setCredDirty(false);
    if (showSuccess) {
      setCredSaved(true);
      setTimeout(() => setCredSaved(false), 2000);
    }
  }

  async function handleSaveCred() {
    setSavingCred(true);
    try {
      await saveCredential(true);
    } catch (e) {
      setPushMsg({ ok: false, text: t("settings.git_section.cred_save_failed", { error: String(e) }) });
      setTimeout(() => setPushMsg(null), 5000);
    } finally {
      setSavingCred(false);
    }
  }

  async function handlePushNow() {
    if (!remoteUrl.trim()) {
      setPushMsg({ ok: false, text: t("settings.git_section.err_no_remote") });
      setTimeout(() => setPushMsg(null), 3000);
      return;
    }
    setPushing(true);
    try {
      const needsHttpsCred = /^https?:\/\//.test(remoteUrl.trim());
      if (needsHttpsCred && !isHttpsCredKind(credKind)) {
        throw new Error(t("settings.git_section.err_https_cred"));
      }
      const shouldPersistFormCred = credDirty || !savedCredKind || savedCredKind !== credKind;
      if (needsHttpsCred && shouldPersistFormCred) {
        await saveCredential(false);
      }
      const result = await api.gitSync(projectId);
      await refreshGitStatus();
      let resultText = t("settings.git_section.sync_result", { pushed: result.pushed, pulled: result.pulled });
      if (result.auto_resolved.length > 0) {
        resultText += t("settings.git_section.sync_conflicts", { n: result.auto_resolved.length });
      }
      setPushMsg({ ok: true, text: resultText });
    } catch (e) {
      setPushMsg({ ok: false, text: t("settings.git_section.sync_failed", { error: String(e) }) });
    } finally {
      setPushing(false);
      setTimeout(() => setPushMsg(null), 5000);
    }
  }

  const CRED_KINDS: [CredKind, string][] = [
    ["https_token", t("settings.git_section.cred_https_token")],
    ["https_userpass", t("settings.git_section.cred_https_userpass")],
    ["ssh_key", t("settings.git_section.cred_ssh_key")],
    ["ssh_agent", t("settings.git_section.cred_ssh_agent")],
  ];

  if (loading) return <p className="text-sm text-on-surface-variant">{t("sidebar.loading_project")}</p>;
  if (loadError) return <p role="alert" className="text-sm text-error">{loadError}</p>;

  return (
    <section className="space-y-8">
      <div>
        <h3 className="text-xs font-bold uppercase tracking-widest text-on-surface-variant/50 border-b border-outline-variant/20 pb-3">
          {t("settings.git_section.section_title")}
        </h3>
      </div>

      {gitStatus && (
        <div className="grid grid-cols-3 gap-3">
          <Stat label={t("git.branch")} value={gitStatus.branch} icon={<GitBranch size={12} />} />
          <Stat label={t("settings.git_section.pending_push")} value={String(gitStatus.ahead)} icon={<ArrowDown size={12} />} />
          <Stat label={t("settings.git_section.pending_commit")} value={String(gitStatus.modified + gitStatus.staged)} />
        </div>
      )}

      <div className="space-y-3">
        <label className="text-2xs text-on-surface-variant/50 uppercase tracking-wider">
          {t("settings.git_section.remote_url")}
        </label>
        <input
          value={remoteUrl}
          onChange={(e) => { setRemoteUrl(stripRemoteUrlUserinfo(e.target.value)); setRemoteDirty(true); }}
          placeholder={t("settings.git_section.remote_url_placeholder")}
          className="w-full text-xs font-mono bg-surface-container border border-outline-variant/20 rounded-lg px-3 py-2 placeholder:text-on-surface-variant/25 focus:outline-none focus:border-primary/50"
        />
        <div className="flex items-center gap-2">
          <label className="text-2xs text-on-surface-variant/50 w-20">
            {t("settings.git_section.remote_branch")}
          </label>
          <input
            value={branch}
            onChange={(e) => { setBranch(e.target.value); setRemoteDirty(true); }}
            className="flex-1 text-xs font-mono bg-surface-container border border-outline-variant/20 rounded-lg px-3 py-2 focus:outline-none focus:border-primary/50"
          />
        </div>
        <button
          onClick={handleSaveRemote}
          disabled={savingRemote || !remoteUrl.trim()}
          className="w-full py-2 rounded-lg text-xs font-medium bg-primary text-on-primary hover:opacity-90 disabled:opacity-40 transition-all flex items-center justify-center gap-1.5"
        >
          {savingRemote ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />}
          {remoteSaved ? t("settings.git_section.saved_ok") : t("settings.git_section.save_remote")}
        </button>
      </div>

      <div className="space-y-3">
        <label className="text-2xs text-on-surface-variant/50 uppercase tracking-wider flex items-center gap-1.5">
          <Shield size={11} />
          {t("settings.git_section.cred_title")}
        </label>
        <div className="grid grid-cols-2 gap-2">
          {CRED_KINDS.map(([k, label]) => (
            <button
              key={k}
              onClick={() => {
                if (k !== credKind) setCredDirty(true);
                setCredKind(k);
              }}
              className={`py-1.5 text-2xs rounded-lg border transition-colors ${
                credKind === k
                  ? "bg-primary/10 border-primary/30 text-primary font-semibold"
                  : "bg-surface-container border-outline-variant/20 text-on-surface-variant/60 hover:border-outline-variant/40"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {credKind === "https_token" && (
          <div className="space-y-2">
            <div className="flex items-center gap-1.5 text-2xs text-on-surface-variant/40">
              <Key size={10} />
              {t("settings.git_section.cred_hint_token")}
            </div>
            <input
              type="password"
              value={httpsToken}
              onChange={(e) => {
                setHttpsToken(e.target.value);
                setCredDirty(true);
              }}
              placeholder="ghp_xxxxxxxxxxxxxxxxxxxx"
              className="w-full text-xs font-mono bg-surface-container border border-outline-variant/20 rounded-lg px-3 py-2 placeholder:text-on-surface-variant/25 focus:outline-none focus:border-primary/50"
            />
          </div>
        )}

        {credKind === "https_userpass" && (
          <div className="space-y-2">
            <div className="flex items-center gap-1.5 text-2xs text-on-surface-variant/40">
              <Key size={10} />
              {t("settings.git_section.cred_hint_userpass")}
            </div>
            <input
              value={httpsUsername}
              onChange={(e) => {
                setHttpsUsername(e.target.value);
                setCredDirty(true);
              }}
              placeholder={t("settings.git_section.cred_username_placeholder")}
              autoComplete="username"
              className="w-full text-xs font-mono bg-surface-container border border-outline-variant/20 rounded-lg px-3 py-2 placeholder:text-on-surface-variant/25 focus:outline-none focus:border-primary/50"
            />
            <input
              type="password"
              value={httpsPassword}
              onChange={(e) => {
                setHttpsPassword(e.target.value);
                setCredDirty(true);
              }}
              placeholder={t("settings.git_section.cred_password_placeholder")}
              autoComplete="current-password"
              className="w-full text-xs font-mono bg-surface-container border border-outline-variant/20 rounded-lg px-3 py-2 placeholder:text-on-surface-variant/25 focus:outline-none focus:border-primary/50"
            />
          </div>
        )}

        {credKind === "ssh_key" && (
          <div className="space-y-2">
            <div className="text-2xs text-on-surface-variant/40">
              {t("settings.git_section.cred_ssh_key_hint")}
            </div>
          </div>
        )}

        {credKind === "ssh_agent" && (
          <p className="text-2xs text-on-surface-variant/50 bg-surface-container px-3 py-2 rounded-lg">
            {t("settings.git_section.cred_ssh_agent_hint")}
          </p>
        )}

        {credKind && credKind !== "ssh_key" && credKind !== "ssh_agent" && (
          <button
            onClick={handleSaveCred}
            disabled={savingCred || remoteDirty || !remoteUrl.trim()}
            className="w-full py-2 rounded-lg text-xs font-medium bg-surface-container border border-outline-variant/20 text-on-surface hover:bg-surface-container-high disabled:opacity-40 transition-all flex items-center justify-center gap-1.5"
          >
            {savingCred ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />}
            {credSaved ? t("settings.git_section.cred_saved_ok") : t("settings.git_section.save_cred")}
          </button>
        )}
      </div>

      <div className="flex items-center gap-2">
        <button
          onClick={handlePushNow}
          disabled={pushing || savingRemote || remoteDirty || !remoteUrl.trim()}
          className="flex-1 py-2 rounded-lg text-xs font-medium bg-primary text-on-primary hover:opacity-90 disabled:opacity-40 transition-all flex items-center justify-center gap-1.5"
        >
          {pushing ? <Loader2 size={13} className="animate-spin" /> : <Send size={13} />}
          {t("settings.git_section.push_now")}
        </button>
        <button
          onClick={refreshGitStatus}
          className="px-3 py-2 rounded-lg text-xs font-medium bg-surface-container border border-outline-variant/20 text-on-surface-variant hover:bg-surface-container-high"
          title={t("settings.git_section.refresh")}
        >
          <RefreshCw size={13} />
        </button>
      </div>

      {pushMsg && (
        <p className={`text-xs ${pushMsg.ok ? "text-primary" : "text-error"}`}>
          {pushMsg.text}
        </p>
      )}
    </section>
  );
}

function Stat({ label, value, icon }: { label: string; value: string; icon?: React.ReactNode }) {
  return (
    <div className="px-3 py-2.5 rounded-lg bg-surface-container-low border border-outline-variant/20">
      <div className="flex items-center gap-1 text-2xs text-on-surface-variant/50 uppercase tracking-wider">
        {icon}
        {label}
      </div>
      <div className="text-sm font-mono font-semibold text-on-surface mt-1 truncate">{value}</div>
    </div>
  );
}
