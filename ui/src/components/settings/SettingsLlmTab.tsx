import { useEffect, useMemo, useState } from "react";
import {
  Bot,
  Check,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Eye,
  EyeOff,
  Image as ImageIcon,
  KeyRound,
  Loader2,
  LockKeyhole,
  Pencil,
  Plus,
  RefreshCw,
  Server,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  api,
  type ActiveLlm,
  type ApprovalMode,
  type CustomProvider,
  type ImageGenerationConfig,
  type LlmGenerationOptions,
  type LlmProfile,
  type LlmProtocol,
  type ReasoningEffort,
  type VisionConfig,
} from "../../lib/tauri";
import { useT, type I18nKey } from "../../i18n";
import { refreshConvIndex } from "../agent/convStorage";
import { AgentAudioToggle } from "./AgentAudioToggle";
import { CompanionConcurrencySettings } from "./CompanionConcurrencySettings";
import { JudgmentModelSettings } from "./JudgmentModelSettings";
import { SettingsTabHeader, SettingsTabShell, settingsHeaderActionClass } from "./SettingsTabLayout";
import { SettingsPendingChanges } from "./SettingsPendingChanges";
import { VoiceReplyGateToggle } from "./VoiceReplyGateToggle";

/** 平台编辑表单的草稿（id 为空表示新增）。 */
interface PlatformDraft {
  id?: string;
  label: string;
  base_url: string;
  protocol: LlmProtocol;
}

interface ProviderDef {
  id: string;
  i18nKey: I18nKey;
  descKey: I18nKey;
  /** 自定义平台：显示名与描述直接来自配置，优先于 i18n 文案。 */
  label?: string;
  description?: string;
  custom?: boolean;
  groupKey?: I18nKey;
  shortName: string;
  keyPlaceholder: string;
  defaultModel: string;
  defaultBaseUrl?: string;
  needsBaseUrl?: boolean;
  authRequired?: boolean;
  local?: boolean;
}

const PROVIDERS: ProviderDef[] = [
  {
    id: "anthropic",
    i18nKey: "settings.llm.providers.anthropic",
    descKey: "settings.llm.desc.anthropic",
    groupKey: "settings.llm.groups.cloud",
    shortName: "A",
    keyPlaceholder: "sk-ant-api03-...",
    defaultModel: "claude-sonnet-4-6",
  },
  {
    id: "gemini",
    i18nKey: "settings.llm.providers.gemini",
    descKey: "settings.llm.desc.gemini",
    groupKey: "settings.llm.groups.cloud",
    shortName: "G",
    keyPlaceholder: "AIza...",
    defaultModel: "gemini-2.5-flash",
  },
  {
    id: "openai",
    i18nKey: "settings.llm.providers.openai",
    descKey: "settings.llm.desc.openai",
    groupKey: "settings.llm.groups.cloud",
    shortName: "O",
    keyPlaceholder: "sk-...",
    defaultModel: "gpt-4o-mini",
    defaultBaseUrl: "https://api.openai.com/v1",
  },
  {
    id: "deepseek",
    i18nKey: "settings.llm.providers.deepseek",
    descKey: "settings.llm.desc.deepseek",
    groupKey: "settings.llm.groups.cloud",
    shortName: "D",
    keyPlaceholder: "sk-...",
    defaultModel: "deepseek-v4-flash",
    defaultBaseUrl: "https://api.deepseek.com",
    needsBaseUrl: true,
  },
  {
    id: "aliyun",
    i18nKey: "settings.llm.providers.aliyun",
    descKey: "settings.llm.desc.aliyun",
    groupKey: "settings.llm.groups.cloud",
    shortName: "Q",
    keyPlaceholder: "sk-...",
    defaultModel: "qwen-turbo",
    defaultBaseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    needsBaseUrl: true,
  },
  {
    id: "doubao",
    i18nKey: "settings.llm.providers.doubao",
    descKey: "settings.llm.desc.doubao",
    groupKey: "settings.llm.groups.cloud",
    shortName: "豆",
    keyPlaceholder: "key_placeholder_doubao",
    defaultModel: "ep-...",
    defaultBaseUrl: "https://ark.cn-beijing.volces.com/api/v3",
    needsBaseUrl: true,
  },
  {
    id: "glm",
    i18nKey: "settings.llm.providers.glm",
    descKey: "settings.llm.desc.glm",
    groupKey: "settings.llm.groups.cloud",
    shortName: "智",
    keyPlaceholder: "sk-...",
    defaultModel: "glm-4.5",
    defaultBaseUrl: "https://open.bigmodel.cn/api/paas/v4",
    needsBaseUrl: true,
  },
  {
    id: "kimi",
    i18nKey: "settings.llm.providers.kimi",
    descKey: "settings.llm.desc.kimi",
    groupKey: "settings.llm.groups.cloud",
    shortName: "K",
    keyPlaceholder: "sk-...",
    defaultModel: "kimi-k2-latest",
    defaultBaseUrl: "https://api.moonshot.cn/v1",
    needsBaseUrl: true,
  },
  {
    id: "minimax",
    i18nKey: "settings.llm.providers.minimax",
    descKey: "settings.llm.desc.minimax",
    groupKey: "settings.llm.groups.cloud",
    shortName: "M",
    keyPlaceholder: "sk-...",
    defaultModel: "MiniMax-M2.7",
    defaultBaseUrl: "https://api.minimax.chat/v1",
    needsBaseUrl: true,
  },
  {
    id: "openrouter",
    i18nKey: "settings.llm.providers.openrouter",
    descKey: "settings.llm.desc.openrouter",
    groupKey: "settings.llm.groups.gateway",
    shortName: "OR",
    keyPlaceholder: "sk-or-v1-...",
    defaultModel: "~openai/gpt-latest",
    defaultBaseUrl: "https://openrouter.ai/api/v1",
    needsBaseUrl: true,
  },
  {
    id: "custom",
    i18nKey: "settings.llm.providers.custom",
    descKey: "settings.llm.desc.custom",
    groupKey: "settings.llm.groups.gateway",
    shortName: "C",
    keyPlaceholder: "sk-...",
    defaultModel: "gpt-4o-mini",
    defaultBaseUrl: "https://your-api.example.com/v1",
    needsBaseUrl: true,
  },
  {
    id: "litellm",
    i18nKey: "settings.llm.providers.litellm",
    descKey: "settings.llm.desc.litellm",
    groupKey: "settings.llm.groups.gateway",
    shortName: "Li",
    keyPlaceholder: "sk-...",
    defaultModel: "gpt-4o-mini",
    defaultBaseUrl: "http://127.0.0.1:4000/v1",
    needsBaseUrl: true,
  },
  {
    id: "opencode",
    i18nKey: "settings.llm.providers.opencode",
    descKey: "settings.llm.desc.opencode",
    groupKey: "settings.llm.groups.gateway",
    shortName: "OC",
    keyPlaceholder: "sk-...",
    defaultModel: "deepseek-v4-flash",
    defaultBaseUrl: "https://opencode.ai/zen/go/v1",
    needsBaseUrl: true,
  },
  {
    id: "oneapi",
    i18nKey: "settings.llm.providers.oneapi",
    descKey: "settings.llm.desc.oneapi",
    groupKey: "settings.llm.groups.gateway",
    shortName: "1A",
    keyPlaceholder: "sk-...",
    defaultModel: "gpt-4o-mini",
    defaultBaseUrl: "http://127.0.0.1:3000/v1",
    needsBaseUrl: true,
  },
  {
    id: "vllm",
    i18nKey: "settings.llm.providers.vllm",
    descKey: "settings.llm.desc.vllm",
    groupKey: "settings.llm.groups.self_hosted",
    shortName: "VL",
    keyPlaceholder: "",
    defaultModel: "local-model",
    defaultBaseUrl: "http://127.0.0.1:8000/v1",
    needsBaseUrl: true,
    authRequired: false,
    local: true,
  },
  {
    id: "sglang",
    i18nKey: "settings.llm.providers.sglang",
    descKey: "settings.llm.desc.sglang",
    groupKey: "settings.llm.groups.self_hosted",
    shortName: "SG",
    keyPlaceholder: "",
    defaultModel: "local-model",
    defaultBaseUrl: "http://127.0.0.1:30000/v1",
    needsBaseUrl: true,
    authRequired: false,
    local: true,
  },
  {
    id: "ollama",
    i18nKey: "settings.llm.providers.ollama",
    descKey: "settings.llm.desc.ollama",
    groupKey: "settings.llm.groups.local",
    shortName: "Ol",
    keyPlaceholder: "",
    defaultModel: "qwen3:4b",
    defaultBaseUrl: "http://127.0.0.1:11434/v1",
    needsBaseUrl: true,
    authRequired: false,
    local: true,
  },
  {
    id: "llamacpp",
    i18nKey: "settings.llm.providers.llamacpp",
    descKey: "settings.llm.desc.llamacpp",
    groupKey: "settings.llm.groups.local",
    shortName: "LC",
    keyPlaceholder: "",
    defaultModel: "local-model",
    defaultBaseUrl: "http://127.0.0.1:8080/v1",
    needsBaseUrl: true,
    authRequired: false,
    local: true,
  },
  {
    id: "lmstudio",
    i18nKey: "settings.llm.providers.lmstudio",
    descKey: "settings.llm.desc.lmstudio",
    groupKey: "settings.llm.groups.local",
    shortName: "LM",
    keyPlaceholder: "",
    defaultModel: "local-model",
    defaultBaseUrl: "http://127.0.0.1:1234/v1",
    needsBaseUrl: true,
    authRequired: false,
    local: true,
  },
];

const PROVIDER_GROUPS: I18nKey[] = [
  "settings.llm.groups.cloud",
  "settings.llm.groups.gateway",
  "settings.llm.groups.self_hosted",
  "settings.llm.groups.local",
];

const REASONING_EFFORTS: ReasoningEffort[] = [
  "provider_default",
  "none",
  "auto",
  "minimal",
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
];

const IMAGE_PROVIDERS: ProviderDef[] = [
  {
    id: "gemini",
    i18nKey: "settings.llm.providers.gemini",
    descKey: "settings.llm.desc.gemini",
    shortName: "G",
    keyPlaceholder: "AIza...",
    defaultModel: "gemini-3.1-flash-image",
    defaultBaseUrl: "https://generativelanguage.googleapis.com/v1beta",
    needsBaseUrl: true,
  },
  {
    id: "openai",
    i18nKey: "settings.llm.providers.openai",
    descKey: "settings.llm.desc.openai",
    shortName: "O",
    keyPlaceholder: "sk-...",
    defaultModel: "gpt-image-1",
    defaultBaseUrl: "https://api.openai.com/v1",
    needsBaseUrl: true,
  },
  {
    id: "aliyun",
    i18nKey: "settings.llm.providers.aliyun",
    descKey: "settings.llm.desc.aliyun",
    shortName: "Q",
    keyPlaceholder: "sk-...",
    defaultModel: "wanx2.1-t2i-turbo",
    defaultBaseUrl: "https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis",
    needsBaseUrl: true,
  },
  {
    id: "doubao",
    i18nKey: "settings.llm.providers.doubao",
    descKey: "settings.llm.desc.doubao",
    shortName: "豆",
    keyPlaceholder: "key_placeholder_doubao",
    defaultModel: "doubao-seedream-5-0-260128",
    defaultBaseUrl: "https://ark.cn-beijing.volces.com/api/v3",
    needsBaseUrl: true,
  },
];

const IMAGE_SIZE_OPTIONS: Record<string, string[]> = {
  doubao: ["2K", "3K", "4K"],
  default: ["1K", "2K"],
};

function aliyunEndpointForModel(model: string, current: string): string {
  const wan26 = /^wan2\.6/i.test(model.trim());
  const url = current.trim();
  const legacyDefault = "https://dashscope.aliyuncs.com/api/v1/services/aigc/text2image/image-synthesis";
  if (wan26) {
    if (!url || url.includes("text2image/image-synthesis")) {
      return (url || legacyDefault).replace(
        "text2image/image-synthesis",
        "image-generation/generation",
      );
    }
    return url;
  }
  if (url.includes("image-generation/generation")) {
    return url.replace("image-generation/generation", "text2image/image-synthesis");
  }
  if (url.includes("multimodal-generation/generation")) {
    return url.replace("multimodal-generation/generation", "text2image/image-synthesis");
  }
  return url || legacyDefault;
}

type ActionState = "idle" | "saving" | "success" | "error";

/** 三档执行审批；选项文案复用输入区下拉的同一套键，避免两处口径漂移。 */
const APPROVAL_MODE_OPTIONS: { id: ApprovalMode; nameKey: I18nKey; descKey: I18nKey }[] = [
  { id: "user", nameKey: "topbar.approval_name_user", descKey: "topbar.approval_user_desc" },
  { id: "auto_review", nameKey: "topbar.approval_name_auto", descKey: "topbar.approval_auto_desc" },
  { id: "full", nameKey: "topbar.approval_name_full", descKey: "topbar.approval_full_desc" },
];

function isValidUrl(value: string) {
  return /^https?:\/\/.+/.test(value);
}

function isValidModel(value: string) {
  return /^[a-zA-Z0-9_./:~-]+$/.test(value);
}

function providerById(id: string | undefined, list: ProviderDef[] = PROVIDERS) {
  return list.find((provider) => provider.id === id);
}

function providerRequiresKey(provider: ProviderDef | undefined) {
  return provider?.authRequired !== false;
}

function imageSizeOptionsFor(provider: string) {
  return IMAGE_SIZE_OPTIONS[provider] ?? IMAGE_SIZE_OPTIONS.default;
}

const VISION_MODEL_DEFAULTS: Record<string, string> = {
  anthropic: "claude-sonnet-4-6",
  gemini: "gemini-2.5-flash",
  openai: "gpt-4o-mini",
  aliyun: "qwen-vl-max",
  glm: "glm-4.5v",
  kimi: "moonshot-v1-8k-vision-preview",
};

function visionDefaultsFor(providerId: string) {
  const provider = PROVIDERS.find((item) => item.id === providerId) ?? PROVIDERS[0];
  return {
    model: VISION_MODEL_DEFAULTS[providerId] ?? provider.defaultModel,
    baseUrl: provider.defaultBaseUrl ?? "",
  };
}

function normalizeImageSizeForProvider(provider: string, size: string) {
  const normalized = size.trim().toUpperCase();
  const options = imageSizeOptionsFor(provider);
  return options.includes(normalized) ? normalized : options[0];
}

export function SettingsLlmTab() {
  const t = useT();
  const [activeLlm, setActiveLlm] = useState<ActiveLlm | null>(null);
  // profile 按 (provider, model) 保存：同一 Provider 下每个模型各有地址与参数。
  const [profiles, setProfiles] = useState<Record<string, Record<string, LlmProfile>>>({});
  const [modelHistory, setModelHistory] = useState<Record<string, string[]>>({});
  const [imageConfig, setImageConfig] = useState<ImageGenerationConfig | null>(null);
  const [keyStatus, setKeyStatus] = useState<Record<string, boolean>>({});
  const [selectedId, setSelectedId] = useState("anthropic");
  const [agentOnline, setAgentOnline] = useState(false);
  const [loading, setLoading] = useState(true);
  // 用户自行添加的第三方平台：每个平台各有 Base URL 与独立 Key。
  const [customProviders, setCustomProviders] = useState<CustomProvider[]>([]);
  const [platformDraft, setPlatformDraft] = useState<PlatformDraft | null>(null);
  const [platformState, setPlatformState] = useState<ActionState>("idle");
  const [platformFeedback, setPlatformFeedback] = useState("");
  // 当前编辑模型的协议覆盖（仅自定义平台生效）。
  const [modelProtocol, setModelProtocol] = useState<LlmProtocol>("auto");

  /** 内置 Provider + 用户自定义平台：左栏列表与右栏详情都从这份合并列表取。 */
  const allProviders = useMemo<ProviderDef[]>(
    () => [
      ...PROVIDERS,
      ...customProviders.map((platform) => ({
        id: platform.id,
        label: platform.label || platform.id,
        description: t("settings.llm.custom_provider_desc", {
          protocol: t(`settings.llm.protocol.${platform.protocol || "auto"}` as I18nKey),
        }),
        custom: true,
        i18nKey: "settings.llm.providers.custom" as I18nKey,
        descKey: "settings.llm.desc.custom" as I18nKey,
        shortName: (platform.label || platform.id).slice(0, 2),
        keyPlaceholder: "sk-...",
        defaultModel: "",
        defaultBaseUrl: platform.base_url ?? "",
        needsBaseUrl: true,
        authRequired: true,
      })),
    ],
    [customProviders, t],
  );

  const selected = useMemo(
    () => allProviders.find((provider) => provider.id === selectedId) ?? allProviders[0],
    [allProviders, selectedId],
  );

  const customDefs = useMemo(
    () => allProviders.filter((provider) => provider.custom),
    [allProviders],
  );

  /** 内置 Provider 走 i18n；自定义平台用配置里的名字。 */
  const providerName = (provider: ProviderDef | undefined) =>
    provider ? provider.label ?? t(provider.i18nKey) : "";
  const providerDesc = (provider: ProviderDef | undefined) =>
    provider ? provider.description ?? t(provider.descKey) : "";
  const [apiKey, setApiKey] = useState("");
  const [model, setModel] = useState(selected.defaultModel);
  const [baseUrl, setBaseUrl] = useState(selected.defaultBaseUrl ?? "");
  const [reasoningEffort, setReasoningEffort] = useState<ReasoningEffort>("provider_default");
  const [maxOutputTokens, setMaxOutputTokens] = useState("");
  const [temperature, setTemperature] = useState("");
  const [contextWindowTokens, setContextWindowTokens] = useState("");
  const [keyVisible, setKeyVisible] = useState(false);
  const [actionState, setActionState] = useState<ActionState>("idle");
  const [feedback, setFeedback] = useState("");
  const [imageProvider, setImageProvider] = useState("gemini");
  const [imageModel, setImageModel] = useState("gemini-3.1-flash-image");
  const [imageBaseUrl, setImageBaseUrl] = useState("https://generativelanguage.googleapis.com/v1beta");
  const [imageSize, setImageSize] = useState("1K");
  const [imageActionState, setImageActionState] = useState<ActionState>("idle");
  const [imageFeedback, setImageFeedback] = useState("");
  const [, setVisionConfig] = useState<VisionConfig | null>(null);
  const [visionEnabled, setVisionEnabled] = useState(false);
  const [visionProvider, setVisionProvider] = useState("gemini");
  const [visionModel, setVisionModel] = useState("gemini-2.5-flash");
  const [visionBaseUrl, setVisionBaseUrl] = useState("");
  const [visionActionState, setVisionActionState] = useState<ActionState>("idle");
  const [visionFeedback, setVisionFeedback] = useState("");
  const [maxToolRounds, setMaxToolRounds] = useState(100);
  const [reflectionBeforeSave, setReflectionBeforeSave] = useState(true);
  const [defaultApprovalMode, setDefaultApprovalMode] = useState<ApprovalMode>("auto_review");
  const [defaultApprovalState, setDefaultApprovalState] = useState<ActionState>("idle");
  const [defaultApprovalFeedback, setDefaultApprovalFeedback] = useState("");
  const [agentBehaviorState, setAgentBehaviorState] = useState<ActionState>("idle");
  const [agentBehaviorFeedback, setAgentBehaviorFeedback] = useState("");
  const imageSizeOptions = useMemo(() => imageSizeOptionsFor(imageProvider), [imageProvider]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        // 平台列表必须先拿到，Key 状态才能覆盖到用户自定义的平台。
        const platforms = await api
          .getCustomProviders()
          .catch(() => [] as CustomProvider[]);
        if (cancelled) return;
        setCustomProviders(platforms);
        const providerIds = [
          ...PROVIDERS.map((provider) => provider.id),
          ...platforms.map((platform) => platform.id),
        ];
        const [active, savedProfiles, imageGen, vision, online, statuses, rounds, reflectSave, history, approvalDefault] = await Promise.all([
          api.getActiveLlm(),
          api.getLlmProfiles(),
          api.getImageGenerationConfig(),
          api.getVisionConfig(),
          api.pingSidecar().catch(() => false),
          Promise.all(
            providerIds.map(async (providerId) => [
              providerId,
              await api.hasApiKey(providerId).catch(() => false),
            ] as const),
          ),
          api.getMaxToolRounds().catch(() => 24),
          api.getReflectionBeforeSave().catch(() => true),
          api.getLlmModelHistory().catch(() => ({}) as Record<string, string[]>),
          // 新会话默认审批档：读不到就按产品默认的「帮我批准」显示，不阻塞整页加载。
          api.getDefaultApprovalMode().catch(() => "auto_review" as ApprovalMode),
        ]);
        if (cancelled) return;
        setActiveLlm(active);
        setProfiles(savedProfiles);
        setModelHistory(history);
        setImageConfig(imageGen);
        setImageProvider(imageGen.provider || "gemini");
        setImageModel(imageGen.model);
        const loadedBase = imageGen.base_url ?? "https://generativelanguage.googleapis.com/v1beta";
        setImageBaseUrl(
          imageGen.provider === "aliyun"
            ? aliyunEndpointForModel(imageGen.model, loadedBase)
            : loadedBase,
        );
        setImageSize(normalizeImageSizeForProvider(imageGen.provider || "gemini", imageGen.size || "1K"));
        setVisionConfig(vision);
        setVisionEnabled(Boolean(vision.enabled));
        setVisionProvider(vision.provider || "gemini");
        setVisionModel(vision.model || "gemini-2.5-flash");
        setVisionBaseUrl(vision.base_url ?? "");
        setKeyStatus(Object.fromEntries(statuses));
        setAgentOnline(online);
        setSelectedId(active.provider || PROVIDERS[0].id);
        setMaxToolRounds(rounds);
        setReflectionBeforeSave(reflectSave);
        setDefaultApprovalMode(approvalDefault);
      } catch (error) {
        console.error("Failed to load LLM settings", error);
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const saved = profiles[selected.id] ?? {};
    const isActive = activeLlm?.provider === selected.id;
    // 切到某个 Provider 时优先落在它当前生效的模型，其次最近用过的模型。
    const preferredModel =
      (isActive && activeLlm?.model) ||
      modelHistory[selected.id]?.[0] ||
      selected.defaultModel;
    const profile = saved[preferredModel];
    setApiKey("");
    setKeyVisible(false);
    setModel(preferredModel);
    setBaseUrl(
      profile?.base_url ??
        (isActive ? activeLlm?.base_url : undefined) ??
        selected.defaultBaseUrl ??
        "",
    );
    setReasoningEffort(
      profile?.reasoning_effort
        ?? (isActive ? activeLlm?.reasoning_effort : undefined)
        ?? "provider_default",
    );
    setMaxOutputTokens(
      String(profile?.max_output_tokens ?? (isActive ? activeLlm?.max_output_tokens : undefined) ?? ""),
    );
    setTemperature(
      String(profile?.temperature ?? (isActive ? activeLlm?.temperature : undefined) ?? ""),
    );
    setContextWindowTokens(
      String(profile?.context_window_tokens ?? (isActive ? activeLlm?.context_window_tokens : undefined) ?? ""),
    );
    setModelProtocol((profile?.protocol as LlmProtocol | undefined) ?? "auto");
    setActionState("idle");
    setFeedback("");
  }, [activeLlm, modelHistory, profiles, selected]);

  const providerProfiles = profiles[selected.id];
  const savedModels = useMemo(
    () => Object.keys(providerProfiles ?? {}).sort(),
    [providerProfiles],
  );
  /** 输入框补全用的历史候选：已经保存成配置的模型不再列出，避免和下面的列表重复。 */
  const modelSuggestions = useMemo(() => {
    const saved = new Set(savedModels);
    return (modelHistory[selected.id] ?? []).filter((item) => !saved.has(item));
  }, [modelHistory, savedModels, selected.id]);

  /** 把某个已保存模型（或历史模型）配置载入表单，便于按模型分别编辑。 */
  function loadModelIntoForm(targetModel: string) {
    const profile = providerProfiles?.[targetModel];
    setModel(targetModel);
    setBaseUrl(profile?.base_url ?? selected.defaultBaseUrl ?? "");
    setReasoningEffort(profile?.reasoning_effort ?? "provider_default");
    setMaxOutputTokens(
      profile?.max_output_tokens != null ? String(profile.max_output_tokens) : "",
    );
    setTemperature(profile?.temperature != null ? String(profile.temperature) : "");
    setContextWindowTokens(
      profile?.context_window_tokens != null ? String(profile.context_window_tokens) : "",
    );
    setModelProtocol((profile?.protocol as LlmProtocol | undefined) ?? "auto");
    setActionState("idle");
    setFeedback("");
  }

  const isCurrent = activeLlm?.provider === selected.id;
  const selectedRequiresKey = providerRequiresKey(selected);
  const hasSavedKey = Boolean(keyStatus[selected.id]);
  const activeProvider = providerById(activeLlm?.provider, allProviders);
  const activeRequiresKey = providerRequiresKey(activeProvider);
  const activeHasCredential = Boolean(
    activeLlm?.provider && (!activeRequiresKey || keyStatus[activeLlm.provider]),
  );

  function validate() {
    if (!isValidModel(model.trim())) {
      setFeedback(t("settings.llm.err_model_invalid"));
      return false;
    }
    if (selected.needsBaseUrl && (!baseUrl.trim() || !isValidUrl(baseUrl.trim()))) {
      setFeedback(t("settings.llm.err_endpoint_invalid"));
      return false;
    }
    if (selectedRequiresKey && !hasSavedKey && !apiKey.trim()) {
      setFeedback(t("settings.llm.err_key_required"));
      return false;
    }
    if (maxOutputTokens.trim()) {
      const value = Number(maxOutputTokens);
      if (!Number.isInteger(value) || value < 1 || value > 1_000_000) {
        setFeedback(t("settings.llm.err_max_output_tokens"));
        return false;
      }
    }
    if (temperature.trim()) {
      const value = Number(temperature);
      if (!Number.isFinite(value) || value < 0 || value > 2) {
        setFeedback(t("settings.llm.err_temperature"));
        return false;
      }
    }
    if (contextWindowTokens.trim()) {
      const value = Number(contextWindowTokens);
      if (!Number.isInteger(value) || value < 1 || value > 10_000_000) {
        setFeedback(t("settings.llm.err_context_window_tokens"));
        return false;
      }
    }
    return true;
  }

  async function saveProfile(activate: boolean) {
    if (!validate()) return;
    setActionState("saving");
    setFeedback("");
    try {
      if (apiKey.trim()) {
        await api.setApiKey(selected.id, apiKey.trim());
        setKeyStatus((current) => ({ ...current, [selected.id]: true }));
        setApiKey("");
      }
      const nextBaseUrl = baseUrl.trim() || undefined;
      const generationOptions: LlmGenerationOptions = {
        reasoningEffort,
        maxOutputTokens: maxOutputTokens.trim() ? Number(maxOutputTokens) : undefined,
        temperature: temperature.trim() ? Number(temperature) : undefined,
        contextWindowTokens: contextWindowTokens.trim() ? Number(contextWindowTokens) : undefined,
        protocol: selected.custom ? modelProtocol : undefined,
      };
      await api.saveLlmProfile(selected.id, model.trim(), nextBaseUrl, generationOptions);
      setModelHistory((current) => {
        const existing = current[selected.id] ?? [];
        const deduped = [model.trim(), ...existing.filter((m) => m !== model.trim())];
        return { ...current, [selected.id]: deduped.slice(0, 10) };
      });
      const savedModelId = model.trim();
      setProfiles((current) => ({
        ...current,
        [selected.id]: {
          ...(current[selected.id] ?? {}),
          [savedModelId]: {
            model: savedModelId,
            base_url: nextBaseUrl,
            reasoning_effort: reasoningEffort,
            max_output_tokens: generationOptions.maxOutputTokens,
            temperature: generationOptions.temperature,
            context_window_tokens: generationOptions.contextWindowTokens,
            protocol: selected.custom ? modelProtocol : undefined,
          },
        },
      }));

      if (activate) {
        if (selected.local) {
          await api.testLlmEndpoint(nextBaseUrl ?? "");
        }
        if (selectedRequiresKey) {
          const credentialSaved = await api.hasApiKey(selected.id);
          if (!credentialSaved) {
            setKeyStatus((current) => ({ ...current, [selected.id]: false }));
            throw new Error(t("settings.llm.err_no_key", { provider: providerName(selected) }));
          }
        }
        await api.setActiveLlm(selected.id, model.trim(), nextBaseUrl, generationOptions);
        await api.restartSidecar();
        const online = await api.pingSidecar();
        setAgentOnline(online);
        setActiveLlm({
          provider: selected.id,
          model: model.trim(),
          base_url: nextBaseUrl,
          reasoning_effort: reasoningEffort,
          max_output_tokens: generationOptions.maxOutputTokens,
          temperature: generationOptions.temperature,
          context_window_tokens: generationOptions.contextWindowTokens,
        });
        void refreshConvIndex();
        window.dispatchEvent(new Event("tlb:llm-config-changed"));
        setFeedback(online ? t("settings.llm.feedback_agent_switched") : t("settings.llm.feedback_agent_not_ready"));
      } else {
        // 不激活也要通知：已绑定该模型的对话，上下文窗口跟着这次保存走。
        // 少了这两行，用户回到对话看到的仍是旧分母，看起来就像「改了没生效」。
        void refreshConvIndex();
        window.dispatchEvent(new Event("tlb:llm-config-changed"));
        setFeedback(t("settings.llm.feedback_saved"));
      }
      setActionState("success");
    } catch (error) {
      setActionState("error");
      setFeedback(`${t("settings.llm.save_failed")}：${String(error)}`);
    }
  }

  /** 打开平台表单：带平台=编辑，不带=新增。 */
  function openPlatformEditor(platform?: CustomProvider) {
    setPlatformDraft({
      id: platform?.id,
      label: platform?.label ?? "",
      base_url: platform?.base_url ?? "",
      protocol: (platform?.protocol as LlmProtocol | undefined) ?? "auto",
    });
    setPlatformState("idle");
    setPlatformFeedback("");
    if (platform) setSelectedId(platform.id);
  }

  async function savePlatform() {
    if (!platformDraft) return;
    const label = platformDraft.label.trim();
    if (!label) {
      setPlatformState("error");
      setPlatformFeedback(t("settings.llm.custom_provider_name"));
      return;
    }
    const existingIds = new Set(customProviders.map((item) => item.id));
    setPlatformState("saving");
    setPlatformFeedback("");
    try {
      const next = await api.upsertCustomProvider({
        id: platformDraft.id,
        label,
        baseUrl: platformDraft.base_url.trim() || undefined,
        protocol: platformDraft.protocol,
      });
      setCustomProviders(next);
      setPlatformDraft(null);
      setPlatformState("success");
      setPlatformFeedback(t("settings.llm.custom_provider_saved"));
      // 新建后直接切到该平台，省得用户再去左栏找一次。
      const created = next.find((item) => !existingIds.has(item.id));
      if (created) setSelectedId(created.id);
    } catch (error) {
      setPlatformState("error");
      setPlatformFeedback(`${t("settings.llm.save_failed")}：${String(error)}`);
    }
  }

  async function removePlatform(platform: CustomProvider) {
    if (!window.confirm(t("settings.llm.custom_provider_delete_confirm"))) return;
    setPlatformState("saving");
    setPlatformFeedback("");
    try {
      const next = await api.deleteCustomProvider(platform.id);
      setCustomProviders(next);
      setKeyStatus((current) => ({ ...current, [platform.id]: false }));
      setPlatformDraft(null);
      if (selectedId === platform.id) setSelectedId("anthropic");
      setPlatformState("success");
      setPlatformFeedback(t("settings.llm.custom_provider_deleted"));
    } catch (error) {
      setPlatformState("error");
      setPlatformFeedback(`${t("settings.llm.save_failed")}：${String(error)}`);
    }
  }

  /** 左栏列表项：内置 Provider 与自定义平台共用一套渲染。 */
  function providerItem(provider: ProviderDef) {
    const isSelected = provider.id === selected.id;
    const isActiveProvider = provider.id === activeLlm?.provider;
    const configured = providerRequiresKey(provider)
      ? Boolean(keyStatus[provider.id])
      : Boolean(profiles[provider.id]);
    return (
      <div key={provider.id} className="group relative">
        <button
          onClick={() => setSelectedId(provider.id)}
          className={`w-full flex items-center gap-3 px-2.5 py-2.5 rounded-md text-left transition-colors ${
            isSelected
              ? "bg-surface-container-lowest text-on-surface"
              : "text-on-surface-variant hover:bg-surface-container"
          }`}
        >
          <span className={`w-8 h-8 rounded-md flex items-center justify-center text-[11px] font-bold ${
            isSelected ? "bg-primary text-on-primary" : "bg-surface-container text-on-surface-variant/60"
          }`}>
            {provider.shortName}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block text-xs font-medium truncate">{providerName(provider)}</span>
            <span className="mt-0.5 flex items-center gap-1.5 text-2xs text-on-surface-variant/40">
              {isActiveProvider
                ? t("settings.llm.current_badge")
                : configured
                  ? t("settings.llm.configured_badge")
                  : t("settings.llm.not_configured_badge")}
            </span>
          </span>
          <ChevronRight size={13} className="text-on-surface-variant/25" />
        </button>
        {provider.custom && (
          <button
            type="button"
            onClick={() => openPlatformEditor(customProviders.find((item) => item.id === provider.id))}
            aria-label={t("settings.llm.custom_provider_edit")}
            className="absolute right-1 top-1 rounded p-1 text-on-surface-variant/35 opacity-0 transition-opacity hover:text-primary group-hover:opacity-100"
          >
            <Pencil size={11} />
          </button>
        )}
      </div>
    );
  }

  async function deleteKey() {
    setActionState("saving");
    try {
      await api.deleteApiKey(selected.id);
      setKeyStatus((current) => ({ ...current, [selected.id]: false }));
      setApiKey("");
      setFeedback(t("settings.llm.feedback_key_deleted"));
      setActionState("success");
    } catch (error) {
      setFeedback(`${t("settings.llm.save_failed")}：${String(error)}`);
      setActionState("error");
    }
  }

  /** 删除某个已保存模型的配置；同模型的历史候选由后端一并清理，这里同步本地状态。 */
  async function handleDeleteSavedModel(targetModel: string) {
    if (!window.confirm(t("settings.llm.saved_models_remove_confirm", { model: targetModel }))) {
      return;
    }
    setActionState("saving");
    try {
      const wasActive = await api.deleteLlmProfile(selected.id, targetModel);
      setProfiles((current) => {
        const remaining = { ...(current[selected.id] ?? {}) };
        delete remaining[targetModel];
        const next = { ...current };
        if (Object.keys(remaining).length > 0) next[selected.id] = remaining;
        else delete next[selected.id];
        return next;
      });
      setModelHistory((current) => {
        const remaining = (current[selected.id] ?? []).filter((m) => m !== targetModel);
        const next = { ...current };
        if (remaining.length > 0) next[selected.id] = remaining;
        else delete next[selected.id];
        return next;
      });
      // 表单正停在这个模型上时不清空输入：它仍是合法的模型 ID，只是回到跟随 Provider 默认地址。
      if (targetModel === model.trim()) {
        setBaseUrl(selected.defaultBaseUrl ?? "");
        setReasoningEffort("provider_default");
        setMaxOutputTokens("");
        setTemperature("");
        setContextWindowTokens("");
        setModelProtocol("auto");
      }
      setFeedback(
        wasActive
          ? t("settings.llm.feedback_profile_deleted_active", { model: targetModel })
          : t("settings.llm.feedback_profile_deleted", { model: targetModel }),
      );
      setActionState("success");
    } catch (error) {
      setActionState("error");
      setFeedback(`${t("settings.llm.save_failed")}：${String(error)}`);
    }
  }

  async function refreshAgentStatus() {
    setAgentOnline(await api.pingSidecar().catch(() => false));
  }

  function selectImageProvider(providerId: string) {
    const provider = IMAGE_PROVIDERS.find((item) => item.id === providerId) ?? IMAGE_PROVIDERS[0];
    setImageProvider(provider.id);
    setImageModel(provider.defaultModel);
    setImageBaseUrl(provider.defaultBaseUrl ?? "");
    setImageSize(normalizeImageSizeForProvider(provider.id, imageSize));
    setImageFeedback("");
    setImageActionState("idle");
  }

  function selectVisionProvider(providerId: string) {
    const defaults = visionDefaultsFor(providerId);
    setVisionProvider(providerId);
    setVisionModel(defaults.model);
    setVisionBaseUrl(defaults.baseUrl);
    setVisionFeedback("");
    setVisionActionState("idle");
  }

  async function saveVisionConfig() {
    if (visionEnabled && (!visionModel.trim() || !isValidModel(visionModel.trim()))) {
      setVisionFeedback(t("settings.llm.vision_err_model"));
      setVisionActionState("error");
      return;
    }
    const provider = PROVIDERS.find((item) => item.id === visionProvider);
    if (
      visionEnabled
      && provider?.needsBaseUrl
      && (!visionBaseUrl.trim() || !isValidUrl(visionBaseUrl.trim()))
    ) {
      setVisionFeedback(t("settings.llm.err_endpoint_invalid"));
      setVisionActionState("error");
      return;
    }
    setVisionActionState("saving");
    setVisionFeedback("");
    try {
      const next: VisionConfig = {
        enabled: visionEnabled,
        provider: visionProvider,
        model: visionModel.trim(),
        base_url: visionBaseUrl.trim() || undefined,
      };
      await api.setVisionConfig(
        next.enabled,
        next.provider,
        next.model,
        next.base_url,
      );
      setVisionConfig(next);
      await api.restartSidecar();
      setAgentOnline(await api.pingSidecar().catch(() => false));
      setVisionFeedback(t("settings.llm.vision_feedback_saved"));
      setVisionActionState("success");
    } catch (error) {
      setVisionFeedback(`${t("settings.llm.save_failed")}：${String(error)}`);
      setVisionActionState("error");
    }
  }

  async function saveImageConfig() {
    if (!imageModel.trim() || !isValidModel(imageModel.trim())) {
      setImageFeedback(t("settings.llm.image_err_model"));
      setImageActionState("error");
      return;
    }
    if (!imageBaseUrl.trim() || !isValidUrl(imageBaseUrl.trim())) {
      setImageFeedback(t("settings.llm.err_endpoint_invalid"));
      setImageActionState("error");
      return;
    }
    setImageActionState("saving");
    setImageFeedback("");
    try {
      const next: ImageGenerationConfig = {
        provider: imageProvider,
        model: imageModel.trim(),
        base_url: imageProvider === "aliyun"
          ? aliyunEndpointForModel(imageModel.trim(), imageBaseUrl.trim())
          : imageBaseUrl.trim(),
        size: normalizeImageSizeForProvider(imageProvider, imageSize),
        quality: imageConfig?.quality ?? "auto",
      };
      await api.setImageGenerationConfig(
        next.provider,
        next.model,
        next.base_url,
        next.size,
        next.quality,
      );
      setImageConfig(next);
      setImageBaseUrl(next.base_url ?? "");
      setImageSize(next.size);
      await api.restartSidecar();
      setAgentOnline(await api.pingSidecar().catch(() => false));
      setImageFeedback(t("settings.llm.image_feedback_saved"));
      setImageActionState("success");
    } catch (error) {
      setImageFeedback(`${t("settings.llm.save_failed")}：${String(error)}`);
      setImageActionState("error");
    }
  }

  /**
   * 新会话默认审批档：改完立即写 `_approval_default.json`，不并入「保存 Agent 行为」——
   * 那一项会重启 sidecar，而档位只影响下一次新建对话，没必要打断正在跑的任务。
   */
  async function changeDefaultApprovalMode(next: ApprovalMode) {
    const previous = defaultApprovalMode;
    if (next === previous) return;
    setDefaultApprovalMode(next);
    setDefaultApprovalState("saving");
    setDefaultApprovalFeedback("");
    try {
      const saved = await api.setDefaultApprovalMode(next);
      setDefaultApprovalMode(saved);
      setDefaultApprovalFeedback(t("settings.llm.default_approval_saved"));
      setDefaultApprovalState("success");
    } catch (error) {
      // 写失败要回到原档位：不能让人以为默认已经放宽。
      setDefaultApprovalMode(previous);
      setDefaultApprovalFeedback(`${t("settings.llm.save_failed")}：${String(error)}`);
      setDefaultApprovalState("error");
    }
  }

  async function saveAgentBehavior() {
    const rounds = Math.min(100, Math.max(20, Math.round(Number(maxToolRounds) || 100)));

    setMaxToolRounds(rounds);
    setAgentBehaviorState("saving");
    setAgentBehaviorFeedback("");
    try {
      await api.setMaxToolRounds(rounds);
      await api.setReflectionBeforeSave(reflectionBeforeSave);
      await api.restartSidecar();
      setAgentOnline(await api.pingSidecar().catch(() => false));
      setAgentBehaviorFeedback(t("settings.llm.agent_behavior_feedback_saved"));
      setAgentBehaviorState("success");
    } catch (error) {
      setAgentBehaviorFeedback(`${t("settings.llm.save_failed")}：${String(error)}`);
      setAgentBehaviorState("error");
    }
  }

  if (loading) {
    return (
      <div className="h-64 flex items-center justify-center text-on-surface-variant/50">
        <Loader2 size={18} className="animate-spin" />
      </div>
    );
  }

  const keyPlaceholder = selected.id === "doubao"
    ? t("settings.llm.key_placeholder_doubao")
    : selected.keyPlaceholder;

  return (
    <SettingsTabShell>
      <SettingsPendingChanges section="llm_profile" />
      <SettingsTabHeader
        title={t("settings.llm.title")}
        description={t("settings.llm.subtitle")}
        actions={
          <button onClick={refreshAgentStatus} className={settingsHeaderActionClass}>
            <RefreshCw size={12} />
            {t("settings.llm.refresh_status")}
          </button>
        }
      />

      <div className="grid grid-cols-3 border border-outline-variant/20 rounded-lg bg-surface-container-lowest overflow-hidden">
        <StatusCell
          icon={<Sparkles size={15} />}
          label={t("settings.llm.current_config")}
          value={activeProvider ? providerName(activeProvider) : t("settings.llm.not_configured")}
          detail={activeLlm?.model || t("settings.llm.select_model")}
          active
        />
        <StatusCell
          icon={agentOnline && activeHasCredential ? <CheckCircle2 size={15} /> : <CircleAlert size={15} />}
          label={t("settings.llm.agent_status_label")}
          value={
            !activeHasCredential
              ? t("settings.llm.status_missing_cred")
              : agentOnline
                ? t("settings.llm.status_ready")
                : t("settings.llm.status_disconnected")
          }
          detail={
            !activeHasCredential
              ? t("settings.llm.status_detail_no_cred", { provider: activeProvider ? providerName(activeProvider) : "Provider" })
              : activeProvider?.local && agentOnline
                ? t("settings.llm.status_detail_local")
                : agentOnline
                ? t("settings.llm.status_detail_online")
                : t("settings.llm.status_detail_offline")
          }
        />
        <StatusCell
          icon={<ShieldCheck size={15} />}
          label={t("settings.llm.cred_store_label")}
          value={t("settings.llm.cred_store_value")}
          detail={t("settings.llm.cred_store_detail")}
        />
      </div>

      <div className="grid grid-cols-[230px_minmax(0,1fr)] h-[520px] border border-outline-variant/20 rounded-lg bg-surface-container-lowest overflow-hidden shadow-[0_8px_24px_rgba(26,28,27,0.03)]">
        <div className="border-r border-outline-variant/20 bg-surface-container-low/45 p-2 flex flex-col min-h-0">
          <div className="px-2 pt-2 pb-3 text-2xs font-semibold uppercase tracking-[0.16em] text-on-surface-variant/40">
            Provider
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto pr-1 space-y-3">
            {PROVIDER_GROUPS.map((groupKey) => {
              const providers = PROVIDERS.filter((provider) => provider.groupKey === groupKey);
              if (!providers.length) return null;
              return (
                <div key={groupKey} className="space-y-1">
                  <div className="sticky top-0 z-10 bg-surface-container-low/95 px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-on-surface-variant/35 backdrop-blur-sm">
                    {t(groupKey)}
                  </div>
                  {providers.map((provider) => providerItem(provider))}
                </div>
              );
            })}

            <div className="space-y-1">
              <div className="sticky top-0 z-10 bg-surface-container-low/95 px-2 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-on-surface-variant/35 backdrop-blur-sm">
                {t("settings.llm.groups.custom")}
              </div>
              {customDefs.map((provider) => providerItem(provider))}
              <button
                type="button"
                onClick={() => openPlatformEditor()}
                className="mt-1 flex w-full items-center justify-center gap-1.5 rounded-md border border-dashed border-outline-variant/35 px-2.5 py-2 text-2xs text-on-surface-variant/55 transition-colors hover:border-primary/40 hover:text-primary"
              >
                <Plus size={11} />
                {t("settings.llm.custom_provider_add")}
              </button>
            </div>
          </div>
        </div>

        <div className="p-6 overflow-y-auto">
          <div className="flex items-start justify-between gap-4 pb-5 border-b border-outline-variant/15">
            <div>
              <div className="flex items-center gap-2">
                <h4 className="text-base font-semibold text-on-surface">{providerName(selected)}</h4>
                {isCurrent && (
                  <span className="text-2xs font-medium text-primary">{t("settings.llm.current_badge")}</span>
                )}
              </div>
              <p className="mt-1 text-xs text-on-surface-variant/45">{providerDesc(selected)}</p>
            </div>
            <div className={`flex items-center gap-1.5 text-2xs ${hasSavedKey || !selectedRequiresKey ? "text-primary" : "text-on-surface-variant/40"}`}>
              {hasSavedKey || !selectedRequiresKey ? <Check size={12} /> : <LockKeyhole size={12} />}
              {!selectedRequiresKey
                ? t("settings.llm.no_key_required")
                : hasSavedKey
                  ? t("settings.llm.cred_secured")
                  : t("settings.llm.no_cred")}
            </div>
          </div>

          <div className="max-w-xl pt-5 space-y-4">
            {platformDraft && (
              <div className="space-y-3 rounded-md border border-primary/25 bg-primary/5 px-4 py-3.5">
                <div className="text-xs font-medium text-on-surface">
                  {platformDraft.id
                    ? t("settings.llm.custom_provider_edit")
                    : t("settings.llm.custom_provider_add")}
                </div>
                <Field
                  label={t("settings.llm.custom_provider_name")}
                  hint={t("settings.llm.custom_provider_name_hint")}
                >
                  <input
                    value={platformDraft.label}
                    onChange={(event) =>
                      setPlatformDraft((draft) =>
                        draft ? { ...draft, label: event.target.value } : draft,
                      )
                    }
                    placeholder={t("settings.llm.custom_provider_name_placeholder")}
                    className="w-full text-xs bg-surface-container border rounded-md px-3 py-2"
                  />
                </Field>
                <Field
                  label={t("settings.llm.custom_provider_base_url")}
                  hint={t("settings.llm.custom_provider_base_url_hint")}
                >
                  <input
                    value={platformDraft.base_url}
                    onChange={(event) =>
                      setPlatformDraft((draft) =>
                        draft ? { ...draft, base_url: event.target.value } : draft,
                      )
                    }
                    placeholder="https://api.commandcode.ai/provider/v1"
                    className="w-full text-xs font-mono bg-surface-container border rounded-md px-3 py-2"
                  />
                </Field>
                <Field
                  label={t("settings.llm.custom_provider_protocol")}
                  hint={t("settings.llm.custom_provider_protocol_hint")}
                >
                  <select
                    value={platformDraft.protocol}
                    onChange={(event) =>
                      setPlatformDraft((draft) =>
                        draft
                          ? { ...draft, protocol: event.target.value as LlmProtocol }
                          : draft,
                      )
                    }
                    className="w-full text-xs bg-surface-container border rounded-md px-3 py-2"
                  >
                    {(["auto", "anthropic", "openai"] as LlmProtocol[]).map((value) => (
                        <option key={value} value={value}>
                          {t(`settings.llm.protocol.${value}` as I18nKey)}
                        </option>
                      ))}
                  </select>
                </Field>
                {platformDraft.id && (
                  <p className="text-2xs text-on-surface-variant/45">
                    {t("settings.llm.custom_provider_id_hint", { id: platformDraft.id })}
                  </p>
                )}
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void savePlatform()}
                    disabled={platformState === "saving"}
                    className="flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-2xs font-medium text-on-primary disabled:opacity-50"
                  >
                    {platformState === "saving" && <Loader2 size={11} className="animate-spin" />}
                    {t("settings.llm.custom_provider_save")}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setPlatformDraft(null);
                      setPlatformFeedback("");
                      setPlatformState("idle");
                    }}
                    className="rounded-md border border-outline-variant/30 px-3 py-1.5 text-2xs text-on-surface-variant"
                  >
                    {t("settings.llm.custom_provider_cancel")}
                  </button>
                  {platformDraft.id && (
                    <button
                      type="button"
                      onClick={() => {
                        const target = customProviders.find(
                          (item) => item.id === platformDraft.id,
                        );
                        if (target) void removePlatform(target);
                      }}
                      className="ml-auto flex items-center gap-1 text-2xs text-error/80 transition-colors hover:text-error"
                    >
                      <Trash2 size={11} />
                      {t("settings.llm.custom_provider_delete")}
                    </button>
                  )}
                </div>
                {platformFeedback && (
                  <p
                    className={`text-2xs ${platformState === "error" ? "text-error" : "text-primary"}`}
                  >
                    {platformFeedback}
                  </p>
                )}
              </div>
            )}

            {selectedRequiresKey ? (
              <Field label={t("settings.llm.key_label")} hint={t("settings.llm.key_hint")}>
                <div className="flex gap-2">
                  <div className="flex-1 flex items-center gap-2 px-3 py-2.5 rounded-md bg-surface-container border border-outline-variant/20 focus-within:border-primary/45">
                    <KeyRound size={14} className="text-on-surface-variant/35" />
                    <input
                      type={keyVisible ? "text" : "password"}
                      value={apiKey}
                      onChange={(event) => setApiKey(event.target.value)}
                      placeholder={hasSavedKey ? t("settings.llm.key_saved_placeholder") : keyPlaceholder}
                      className="min-w-0 flex-1 bg-transparent border-none outline-none text-xs font-mono placeholder:text-on-surface-variant/30"
                    />
                    <button
                      onClick={() => setKeyVisible((visible) => !visible)}
                      className="text-on-surface-variant/35 hover:text-on-surface transition-colors"
                      aria-label={keyVisible ? t("settings.llm.hide_key") : t("settings.llm.show_key")}
                    >
                      {keyVisible ? <EyeOff size={14} /> : <Eye size={14} />}
                    </button>
                  </div>
                  {hasSavedKey && (
                    <button
                      onClick={deleteKey}
                      className="px-3 rounded-md border border-outline-variant/20 text-on-surface-variant/40 hover:text-error hover:bg-error/5 transition-colors"
                      title={t("settings.llm.delete_key_title")}
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              </Field>
            ) : (
              <div className="flex items-center gap-2 rounded-md border border-primary/15 bg-primary/5 px-3 py-2.5 text-xs text-primary">
                <Server size={14} />
                {t("settings.llm.local_no_key_hint")}
              </div>
            )}

            <Field label={t("settings.llm.model_field")} hint={t("settings.llm.model_hint")}>
              <input
                value={model}
                onChange={(event) => setModel(event.target.value)}
                list={`llm-model-suggestions-${selected.id}`}
                autoComplete="off"
                className="w-full text-xs font-mono bg-surface-container border rounded-md px-3 py-2.5"
              />
              {modelSuggestions.length > 0 && (
                <>
                  <datalist id={`llm-model-suggestions-${selected.id}`}>
                    {modelSuggestions.map((suggestion) => (
                      <option key={suggestion} value={suggestion} />
                    ))}
                  </datalist>
                  <p className="mt-1.5 text-[11px] text-on-surface-variant/55">
                    {t("settings.llm.model_suggestions_hint")}
                  </p>
                </>
              )}
            </Field>

            {savedModels.length > 0 && (
              <Field
                label={t("settings.llm.saved_models")}
                hint={t("settings.llm.saved_models_hint")}
              >
                <div className="flex flex-col gap-1.5">
                  {savedModels.map((savedModel) => {
                    const savedProfile = providerProfiles?.[savedModel];
                    const isEditing = savedModel === model.trim();
                    const isActiveModel =
                      activeLlm?.provider === selected.id && activeLlm?.model === savedModel;
                    return (
                      <div
                        key={savedModel}
                        className={`flex w-full items-center gap-1 rounded-md border pr-1 transition-colors ${
                          isEditing
                            ? "border-primary/40 bg-primary/5"
                            : "border-outline-variant/20 bg-surface-container-low/40 hover:border-primary/25"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => loadModelIntoForm(savedModel)}
                          title={t("settings.llm.saved_models_edit")}
                          className="flex min-w-0 flex-1 items-center gap-2 rounded-md px-3 py-2 text-left"
                        >
                          <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-on-surface">
                            {savedModel}
                          </span>
                          <span className="hidden max-w-[46%] shrink-0 truncate font-mono text-[10px] text-on-surface-variant/45 sm:block">
                            {savedProfile?.base_url ?? t("settings.llm.saved_models_default_endpoint")}
                          </span>
                          {isActiveModel && (
                            <span className="shrink-0 rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] text-primary">
                              {t("settings.llm.saved_models_current")}
                            </span>
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDeleteSavedModel(savedModel)}
                          title={t("settings.llm.saved_models_remove")}
                          aria-label={t("settings.llm.saved_models_remove")}
                          className="shrink-0 rounded p-1.5 text-on-surface-variant/40 transition-colors hover:bg-error/10 hover:text-error"
                        >
                          <Trash2 size={12} />
                        </button>
                      </div>
                    );
                  })}
                </div>
              </Field>
            )}

            {selected.needsBaseUrl && (
              <Field label={t("settings.llm.endpoint_label")} hint={t("settings.llm.endpoint_hint")}>
                <div className="relative">
                  <Server size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant/35" />
                  <input
                    value={baseUrl}
                    onChange={(event) => setBaseUrl(event.target.value)}
                    placeholder={t("settings.llm.endpoint_placeholder")}
                    className="w-full text-xs font-mono bg-surface-container border rounded-md pl-9 pr-3 py-2.5"
                  />
                </div>
              </Field>
            )}

            {selected.custom && (
              <Field
                label={t("settings.llm.model_protocol")}
                hint={t("settings.llm.model_protocol_hint")}
              >
                <select
                  value={modelProtocol}
                  onChange={(event) => setModelProtocol(event.target.value as LlmProtocol)}
                  className="w-full text-xs bg-surface-container border rounded-md px-3 py-2.5"
                >
                  {(["auto", "anthropic", "openai"] as LlmProtocol[]).map((value) => (
                        <option key={value} value={value}>
                          {t(`settings.llm.protocol.${value}` as I18nKey)}
                        </option>
                      ))}
                </select>
              </Field>
            )}

            <details className="rounded-md border border-outline-variant/20 bg-surface-container-low/35 px-4 py-3">
              <summary className="cursor-pointer select-none text-xs font-medium text-on-surface">
                {t("settings.llm.inference_advanced")}
              </summary>
              <p className="mt-1 text-2xs leading-relaxed text-on-surface-variant/45">
                {t("settings.llm.inference_advanced_hint")}
              </p>
              <div className="mt-4 grid grid-cols-2 gap-4">
                <div className="col-span-2">
                  <Field label={t("settings.llm.reasoning_effort")} hint={t("settings.llm.reasoning_effort_hint")}>
                    <select
                      value={reasoningEffort}
                      onChange={(event) => setReasoningEffort(event.target.value as ReasoningEffort)}
                      className="w-full text-xs bg-surface-container border rounded-md px-3 py-2.5"
                    >
                      {REASONING_EFFORTS.map((effort) => (
                        <option key={effort} value={effort}>
                          {t(`settings.llm.reasoning.${effort}` as I18nKey)}
                        </option>
                      ))}
                    </select>
                  </Field>
                </div>
                <Field label={t("settings.llm.max_output_tokens")} hint={t("settings.llm.max_output_tokens_hint")}>
                  <input
                    type="number"
                    min={1}
                    max={1_000_000}
                    step={1}
                    value={maxOutputTokens}
                    onChange={(event) => setMaxOutputTokens(event.target.value)}
                    placeholder={t("settings.llm.provider_default_placeholder")}
                    className="w-full text-xs font-mono bg-surface-container border rounded-md px-3 py-2.5"
                  />
                </Field>
                <Field label={t("settings.llm.temperature")} hint={t("settings.llm.temperature_hint")}>
                  <input
                    type="number"
                    min={0}
                    max={2}
                    step={0.1}
                    value={temperature}
                    onChange={(event) => setTemperature(event.target.value)}
                    placeholder={t("settings.llm.provider_default_placeholder")}
                    className="w-full text-xs font-mono bg-surface-container border rounded-md px-3 py-2.5"
                  />
                </Field>
                <Field label={t("settings.llm.context_window_tokens")} hint={t("settings.llm.context_window_tokens_hint")}>
                  <input
                    type="number"
                    min={1}
                    max={10_000_000}
                    step={1}
                    value={contextWindowTokens}
                    onChange={(event) => setContextWindowTokens(event.target.value)}
                    placeholder={t("settings.llm.provider_default_placeholder")}
                    className="w-full text-xs font-mono bg-surface-container border rounded-md px-3 py-2.5"
                  />
                </Field>
              </div>
            </details>

            {feedback && (
              <div className={`flex items-center gap-2 px-3 py-2.5 rounded-md text-xs ${
                actionState === "error"
                  ? "bg-error/5 text-error"
                  : "bg-primary/10 text-primary"
              }`}>
                {actionState === "error" ? <CircleAlert size={13} /> : <CheckCircle2 size={13} />}
                {feedback}
              </div>
            )}

            <div className="pt-2 flex items-center justify-between gap-3">
              <div className="text-2xs leading-relaxed text-on-surface-variant/40">
                {t("settings.llm.save_hint")}
              </div>
              <div className="flex items-center gap-2 flex-shrink-0">
                <button
                  onClick={() => saveProfile(false)}
                  disabled={actionState === "saving"}
                  className="px-3.5 py-2 rounded-md border border-outline-variant/25 text-xs font-medium text-on-surface-variant hover:bg-surface-container transition-colors disabled:opacity-50"
                >
                  {t("settings.llm.save_config")}
                </button>
                <button
                  onClick={() => saveProfile(true)}
                  disabled={actionState === "saving"}
                  className="min-w-[122px] px-4 py-2 rounded-md bg-primary text-on-primary text-xs font-medium hover:opacity-90 transition-opacity disabled:opacity-50 flex items-center justify-center gap-1.5"
                >
                  {actionState === "saving" ? <Loader2 size={13} className="animate-spin" /> : <Bot size={13} />}
                  {t("settings.llm.save_and_enable")}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="border border-outline-variant/20 rounded-lg bg-surface-container-lowest p-6 shadow-[0_8px_24px_rgba(26,28,27,0.03)]">
        <div className="flex items-start justify-between gap-6">
          <div>
            <div className="flex items-center gap-2 text-primary">
              <Eye size={15} />
              <h4 className="text-sm font-semibold text-on-surface">{t("settings.llm.vision_title")}</h4>
            </div>
            <p className="mt-1 text-xs leading-relaxed text-on-surface-variant/45">
              {t("settings.llm.vision_subtitle")}
            </p>
          </div>
          <div className={`flex flex-shrink-0 items-center gap-1.5 text-2xs ${keyStatus[visionProvider] ? "text-primary" : "text-on-surface-variant/40"}`}>
            {keyStatus[visionProvider] ? <Check size={12} /> : <LockKeyhole size={12} />}
            {keyStatus[visionProvider] ? t("settings.llm.vision_key_ready") : t("settings.llm.vision_key_missing")}
          </div>
        </div>

        <label className="mt-5 flex items-start gap-3 cursor-pointer">
          <input
            type="checkbox"
            checked={visionEnabled}
            onChange={(event) => {
              setVisionEnabled(event.target.checked);
              setVisionFeedback("");
              setVisionActionState("idle");
            }}
            className="mt-0.5 accent-primary"
          />
          <span>
            <span className="block text-xs font-medium text-on-surface">{t("settings.llm.vision_enabled")}</span>
            <span className="block mt-0.5 text-2xs leading-relaxed text-on-surface-variant/45">
              {t("settings.llm.vision_enabled_hint")}
            </span>
          </span>
        </label>

        <div className={`mt-5 space-y-4 transition-opacity ${visionEnabled ? "opacity-100" : "opacity-45 pointer-events-none"}`}>
          <CompactField label={t("settings.llm.vision_provider")} hint={t("settings.llm.vision_provider_hint")}>
            <select
              value={visionProvider}
              onChange={(event) => selectVisionProvider(event.target.value)}
              disabled={!visionEnabled}
              className="h-10 w-full text-xs bg-surface-container border border-outline-variant/25 rounded-md px-3 outline-none focus:border-primary/45 disabled:opacity-60"
            >
              {PROVIDERS.map((provider) => (
                <option key={provider.id} value={provider.id}>{t(provider.i18nKey)}</option>
              ))}
            </select>
          </CompactField>

          <CompactField label={t("settings.llm.vision_model")} hint={t("settings.llm.vision_model_hint")}>
            <input
              value={visionModel}
              onChange={(event) => setVisionModel(event.target.value)}
              disabled={!visionEnabled}
              className="h-10 w-full text-xs font-mono bg-surface-container border border-outline-variant/25 rounded-md px-3 outline-none focus:border-primary/45 disabled:opacity-60"
            />
          </CompactField>

          <CompactField label={t("settings.llm.endpoint_label")} hint={t("settings.llm.vision_endpoint_hint")}>
            <div className="relative h-10">
              <Server size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant/35" />
              <input
                value={visionBaseUrl}
                onChange={(event) => setVisionBaseUrl(event.target.value)}
                disabled={!visionEnabled}
                placeholder={PROVIDERS.find((item) => item.id === visionProvider)?.defaultBaseUrl ?? ""}
                className="h-10 w-full text-xs font-mono bg-surface-container border border-outline-variant/25 rounded-md pl-9 pr-3 outline-none focus:border-primary/45 disabled:opacity-60"
              />
            </div>
          </CompactField>
        </div>

        {visionFeedback && (
          <div className={`mt-4 flex items-center gap-2 px-3 py-2.5 rounded-md text-xs ${
            visionActionState === "error"
              ? "bg-error/5 text-error"
              : "bg-primary/10 text-primary"
          }`}>
            {visionActionState === "error" ? <CircleAlert size={13} /> : <CheckCircle2 size={13} />}
            {visionFeedback}
          </div>
        )}

        <div className="mt-5 flex items-center justify-between gap-4 border-t border-outline-variant/15 pt-4">
          <p className="text-2xs leading-relaxed text-on-surface-variant/40">
            {t("settings.llm.vision_save_hint")}
          </p>
          <button
            onClick={() => void saveVisionConfig()}
            disabled={visionActionState === "saving"}
            className="h-10 min-w-[132px] px-4 rounded-md bg-primary text-on-primary text-xs font-medium hover:opacity-90 transition-opacity disabled:opacity-50 flex items-center justify-center gap-1.5 flex-shrink-0"
          >
            {visionActionState === "saving" ? <Loader2 size={13} className="animate-spin" /> : <Eye size={13} />}
            {t("settings.llm.vision_save")}
          </button>
        </div>
      </div>

      <div className="border border-outline-variant/20 rounded-lg bg-surface-container-lowest p-6 shadow-[0_8px_24px_rgba(26,28,27,0.03)]">
        <div className="flex items-start justify-between gap-6">
          <div>
            <div className="flex items-center gap-2 text-primary">
              <ImageIcon size={15} />
              <h4 className="text-sm font-semibold text-on-surface">{t("settings.llm.image_title")}</h4>
            </div>
            <p className="mt-1 text-xs leading-relaxed text-on-surface-variant/45">
              {t("settings.llm.image_subtitle")}
            </p>
          </div>
          <div className={`flex flex-shrink-0 items-center gap-1.5 text-2xs ${keyStatus[imageProvider] ? "text-primary" : "text-on-surface-variant/40"}`}>
            {keyStatus[imageProvider] ? <Check size={12} /> : <LockKeyhole size={12} />}
            {keyStatus[imageProvider] ? t("settings.llm.image_key_ready") : t("settings.llm.image_key_missing")}
          </div>
        </div>

        <div className="mt-5 grid grid-cols-[minmax(0,1fr)_140px] gap-4">
          <CompactField label={t("settings.llm.image_provider")} hint={t("settings.llm.image_provider_hint")}>
            <select
              value={imageProvider}
              onChange={(event) => selectImageProvider(event.target.value)}
              className="h-10 w-full text-xs bg-surface-container border border-outline-variant/25 rounded-md px-3 outline-none focus:border-primary/45"
            >
              {IMAGE_PROVIDERS.map((provider) => (
                <option key={provider.id} value={provider.id}>{t(provider.i18nKey)}</option>
              ))}
            </select>
          </CompactField>
          <CompactField label={t("settings.llm.image_size")} hint={t("settings.llm.image_size_hint")}>
            <select
              value={imageSize}
              onChange={(event) => setImageSize(event.target.value)}
              className="h-10 w-full text-xs bg-surface-container border border-outline-variant/25 rounded-md px-3 outline-none focus:border-primary/45"
            >
              {imageSizeOptions.map((size) => (
                <option key={size} value={size}>{size}</option>
              ))}
            </select>
          </CompactField>
        </div>

        <div className="mt-4 grid gap-4">
          <CompactField label={t("settings.llm.image_model")} hint={t("settings.llm.image_model_hint")}>
            <input
              value={imageModel}
              onChange={(event) => {
                const next = event.target.value;
                setImageModel(next);
                if (imageProvider === "aliyun") {
                  setImageBaseUrl((current) => aliyunEndpointForModel(next, current));
                }
              }}
              className="h-10 w-full text-xs font-mono bg-surface-container border border-outline-variant/25 rounded-md px-3 outline-none focus:border-primary/45"
            />
          </CompactField>

          <CompactField
            label={t("settings.llm.endpoint_label")}
            hint={imageProvider === "aliyun"
              ? t("settings.llm.image_endpoint_hint_aliyun")
              : t("settings.llm.image_endpoint_hint")}
          >
            <div className="relative h-10">
              <Server size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-on-surface-variant/35" />
              <input
                value={imageBaseUrl}
                onChange={(event) => setImageBaseUrl(event.target.value)}
                className="h-10 w-full text-xs font-mono bg-surface-container border border-outline-variant/25 rounded-md pl-9 pr-3 outline-none focus:border-primary/45"
              />
            </div>
          </CompactField>
        </div>

        {imageFeedback && (
          <div className={`mt-4 flex items-center gap-2 px-3 py-2.5 rounded-md text-xs ${
            imageActionState === "error"
              ? "bg-error/5 text-error"
              : "bg-primary/10 text-primary"
          }`}>
            {imageActionState === "error" ? <CircleAlert size={13} /> : <CheckCircle2 size={13} />}
            {imageFeedback}
          </div>
        )}

        <div className="mt-5 flex items-center justify-between gap-4 border-t border-outline-variant/15 pt-4">
          <p className="text-2xs leading-relaxed text-on-surface-variant/40">
            {t("settings.llm.image_save_hint")}
          </p>
          <button
            onClick={saveImageConfig}
            disabled={imageActionState === "saving"}
            className="h-10 min-w-[132px] px-4 rounded-md bg-primary text-on-primary text-xs font-medium hover:opacity-90 transition-opacity disabled:opacity-50 flex items-center justify-center gap-1.5 flex-shrink-0"
          >
            {imageActionState === "saving" ? <Loader2 size={13} className="animate-spin" /> : <ImageIcon size={13} />}
            {t("settings.llm.image_save")}
          </button>
        </div>
      </div>

      <div className="border border-outline-variant/20 rounded-lg bg-surface-container-lowest p-6 shadow-[0_8px_24px_rgba(26,28,27,0.03)]">
        <div className="flex items-start justify-between gap-6">
          <div>
            <div className="flex items-center gap-2 text-primary">
              <Bot size={15} />
              <h4 className="text-sm font-semibold text-on-surface">{t("settings.llm.agent_behavior_title")}</h4>
            </div>
            <p className="mt-1 text-xs leading-relaxed text-on-surface-variant/45">
              {t("settings.llm.agent_behavior_subtitle")}
            </p>
          </div>
        </div>

        <div className="mt-5 grid gap-4">
          <CompactField label={t("settings.llm.max_tool_rounds")} hint={t("settings.llm.max_tool_rounds_hint")}>
            <input
              type="number"
              min={20}
              max={100}
              value={maxToolRounds}
              onChange={(event) => setMaxToolRounds(Number(event.target.value))}
              className="h-10 w-full text-xs font-mono bg-surface-container border border-outline-variant/25 rounded-md px-3 outline-none focus:border-primary/45"
            />
          </CompactField>
          <p className="text-2xs leading-relaxed text-on-surface-variant/40 -mt-2">
            {t("settings.llm.max_tool_rounds_desc")}
          </p>
          <label className="flex items-start gap-3 cursor-pointer">
            <input
              type="checkbox"
              checked={reflectionBeforeSave}
              onChange={(event) => setReflectionBeforeSave(event.target.checked)}
              className="mt-0.5"
            />
            <span>
              <span className="block text-xs font-medium text-on-surface">{t("settings.llm.reflection_before_save")}</span>
              <span className="mt-0.5 block text-2xs text-on-surface-variant/40">{t("settings.llm.reflection_before_save_hint")}</span>
            </span>
          </label>

          <CompactField
            label={t("settings.llm.default_approval_label")}
            hint={t("settings.llm.default_approval_hint")}
          >
            <select
              value={defaultApprovalMode}
              onChange={(event) => void changeDefaultApprovalMode(event.target.value as ApprovalMode)}
              className="h-10 w-full text-xs bg-surface-container border border-outline-variant/25 rounded-md px-3 outline-none focus:border-primary/45"
            >
              {APPROVAL_MODE_OPTIONS.map((option) => (
                <option key={option.id} value={option.id}>{t(option.nameKey)}</option>
              ))}
            </select>
          </CompactField>
          <p className="text-2xs leading-relaxed text-on-surface-variant/40 -mt-2">
            {t(
              APPROVAL_MODE_OPTIONS.find((option) => option.id === defaultApprovalMode)?.descKey
                ?? "topbar.approval_auto_desc",
            )}
          </p>
          {defaultApprovalFeedback && (
            <p
              className={`text-2xs leading-relaxed ${
                defaultApprovalState === "error" ? "text-error" : "text-primary"
              }`}
              role="status"
            >
              {defaultApprovalFeedback}
            </p>
          )}

        </div>

        <AgentAudioToggle />

        {agentBehaviorFeedback && (
          <div className={`mt-4 flex items-center gap-2 px-3 py-2.5 rounded-md text-xs ${
            agentBehaviorState === "error"
              ? "bg-error/5 text-error"
              : "bg-primary/10 text-primary"
          }`}>
            {agentBehaviorState === "error" ? <CircleAlert size={13} /> : <CheckCircle2 size={13} />}
            {agentBehaviorFeedback}
          </div>
        )}

        <div className="mt-5 flex items-center justify-between gap-4 border-t border-outline-variant/15 pt-4">
          <p className="text-2xs leading-relaxed text-on-surface-variant/40">
            {t("settings.llm.agent_behavior_save_hint")}
          </p>
          <button
            onClick={() => void saveAgentBehavior()}
            disabled={agentBehaviorState === "saving"}
            className="h-10 min-w-[132px] px-4 rounded-md bg-primary text-on-primary text-xs font-medium hover:opacity-90 transition-opacity disabled:opacity-50 flex items-center justify-center gap-1.5 flex-shrink-0"
          >
            {agentBehaviorState === "saving" ? <Loader2 size={13} className="animate-spin" /> : <Bot size={13} />}
            {t("settings.llm.agent_behavior_save")}
          </button>
        </div>
      </div>
      <JudgmentModelSettings />
      <VoiceReplyGateToggle />
      <CompanionConcurrencySettings />
    </SettingsTabShell>
  );
}

function StatusCell({
  icon,
  label,
  value,
  detail,
  active = false,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  detail: string;
  active?: boolean;
}) {
  return (
    <div className="p-4 border-r last:border-r-0 border-outline-variant/20">
      <div className={`flex items-center gap-2 text-2xs font-medium ${active ? "text-primary" : "text-on-surface-variant/45"}`}>
        {icon}
        {label}
      </div>
      <div className="mt-2 text-sm font-semibold text-on-surface truncate">{value}</div>
      <div className="mt-0.5 text-2xs text-on-surface-variant/40 truncate">{detail}</div>
    </div>
  );
}

function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 flex items-baseline justify-between gap-3">
        <span className="text-xs font-medium text-on-surface">{label}</span>
        <span className="text-2xs text-on-surface-variant/35">{hint}</span>
      </span>
      {children}
    </label>
  );
}

function CompactField({
  label,
  hint,
  children,
}: {
  label: string;
  hint: string;
  children: React.ReactNode;
}) {
  return (
    <label className="block min-w-0">
      <span className="mb-1.5 flex h-5 items-center justify-between gap-3">
        <span className="text-xs font-medium text-on-surface">{label}</span>
        <span className="truncate text-2xs text-on-surface-variant/35">{hint}</span>
      </span>
      {children}
    </label>
  );
}
