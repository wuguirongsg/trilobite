import { requestSidecarJson, resolveSidecarPort } from "../sidecar";
import { api } from "../tauri";
import { judgeAddresseeByRule, type AddresseeVerdict } from "./addressee";

type JudgeVerdict = "yes" | "no" | "uncertain";

interface NoulAnswer {
  type?: string;
  noul?: number;
}

interface EvaluateResponse {
  ok: boolean;
  elapsed_ms: number;
  thresholds: { no: number; yes: number };
  results: Record<string, { answer: NoulAnswer; verdict: JudgeVerdict | null }>;
}

/** 判定超时：超时就按「在跟我说」处理，宁可多答一句，也不要卡着不出声。 */
const JEV_TIMEOUT_MS = 2500;

/**
 * 「这句说完没有」的门槛。
 *
 * 两个方向的代价不对等：把说完的句子当成没说完，用户要干等好几秒才听到回答；
 * 把没说完的当成说完，就是抢答 + 后半句被丢掉。所以原则仍是「只有模型认为
 * 没落地才挂起」，但**门槛不能再取 0.25**——REQ-198 用真实句子量过：
 *
 *   「你再查一下现在的实时天气吧，最好是」→ 0.24 / 0.26 / 0.30 / 0.29
 *   「我刚才试了一下，提交了一些资料，然后」→ 0.27 / 0.28
 *   「你觉得这个方案怎么样」（完整问句）→ 0.94 / 0.95
 *
 * 同一个输入四次跨在 0.25 两侧，行为不可复现；而完整的问句远在 0.94。
 * 取 0.35 让 0.2–0.3 这一段整体算「没落地」，对完整句子没有任何影响。
 *
 * 注意：这个阈值只是**兜底**——模型对「然后」这类显式连词反而不敏感（给 0.27），
 * 确定性判据在 incomplete.ts 的词表里，两层的取舍见那里的注释。
 */
const INCOMPLETE_NO = 0.35;

/**
 * 判定阈值（用真实数据校准，不是拍脑袋）。
 *
 * 沉默的门槛刻意抬得比回答高：用户实测反馈「正常问题被当成不用回答」比多答更奇怪。
 * 实测：现在几点了 0.76 / 帮我把灯关掉 0.88 → 明显在问它；
 * 今天好像要下雨 0.09 → 明显不是；你吃饭了没有 0.44(third 0.54)、
 * 那我们下午几点出发 0.31(third 0.61) → 都是介于两者之间，一律回答。
 */
const ADDRESSED_YES = 0.7;
const ADDRESSED_NO = 0.25;
const THIRD_PARTY_YES = 0.65;
const WAKE_YES = 0.5;

/** 设置页保存的判定模型配置（设置 → LLM 服务 → 判断模型）。 */
interface JevRuntimeConfig {
  /** 「启用判断模型」开关：管"用不用模型"，与「接话判断」开关各管一段。 */
  enabled: boolean;
  model?: string;
  baseUrl?: string;
}

/**
 * 读一次设置里保存的判定模型配置。
 *
 * 这段以前是断的：请求体不带 model / base_url 时，sidecar 会回落到写死的官方默认
 * （api.typesafe.ai + jev-latest），于是把端点改成聚合网关（例如 OpenCode 的
 * /inference/systemone/v1）只在「测试连接」「试跑」里生效，真正跑起来的语音判定
 * 仍然打官方地址，用网关的 Key 换一个 401，再静默退回规则——配置看起来存了，实际没用上。
 *
 * 缓存 30s：一局对话里不会每句都 invoke 一次，改了端点也能在半分钟内生效。
 */
const JEV_CONFIG_TTL_MS = 30_000;
let jevConfigCache: { at: number; value: JevRuntimeConfig | null } | null = null;

async function loadJevConfig(): Promise<JevRuntimeConfig | null> {
  const now = Date.now();
  if (jevConfigCache && now - jevConfigCache.at < JEV_CONFIG_TTL_MS) return jevConfigCache.value;
  try {
    const config = await api.getJudgmentConfig();
    const value: JevRuntimeConfig = {
      enabled: Boolean(config.enabled),
      model: config.model?.trim() || undefined,
      baseUrl: config.base_url?.trim() || undefined,
    };
    jevConfigCache = { at: now, value };
    return value;
  } catch (error) {
    // 读不到配置不该让判定失效：保持原样（服务端按默认值走），过一会儿再试。
    console.debug("[voice] jev_config_unavailable", { error: String(error) });
    jevConfigCache = { at: now, value: null };
    return null;
  }
}

async function askJev(
  text: string,
  recent: string[],
  config: JevRuntimeConfig | null,
): Promise<EvaluateResponse | null> {
  const port = await resolveSidecarPort();
  // recent 是「前几句」那一列，服务端单独放，不拼进 state 的「这句话」里。
  const body: Record<string, unknown> = { state: text, preset: "voice_addressee", recent };
  // 只带非空值：空串会被服务端当成覆盖值，反而把默认端点清掉。
  if (config?.model) body.model = config.model;
  if (config?.baseUrl) body.base_url = config.baseUrl;
  const call = requestSidecarJson<EvaluateResponse>(port, "/judgment/evaluate", {
    method: "POST",
    body,
  });
  return Promise.race([
    call,
    new Promise<null>((resolve) => {
      setTimeout(() => resolve(null), JEV_TIMEOUT_MS);
    }),
  ]);
}

function noul(data: EvaluateResponse, question: string): number | null {
  const value = data.results?.[question]?.answer?.noul;
  return typeof value === "number" ? value : null;
}

/**
 * 接话判断（REQ-195）：规则先判，灰区再问 Jev。
 *
 * 顺序是先便宜后昂贵——规则能当场定论的（叫名字、叫别人、明确请求、
 * 我们+家庭事务、让屋里人弄家电）不再花 0.8 秒问模型；只有规则标 weak 的
 * 句子才交给 Jev 读语义。
 *
 * 失败方向一律偏向「在跟我说」：Jev 没配、超时、报错、或落在中间地带，
 * 全部回落到规则结论。助手可以多说一句，但绝不能因为一次判定失败就对用户沉默。
 */
/** 接话结论 + 「这句说完没有」，同一次 Jev 调用里一起取回，不额外多花一次往返。 */
export type UtteranceVerdict = AddresseeVerdict & {
  /** undefined = 没问出结论（规则直接定案或 Jev 不可用），调用方按规则兜底。 */
  complete?: boolean;
};

export async function judgeAddressee(
  text: string,
  options: { useJev: boolean; recent?: string[] },
): Promise<UtteranceVerdict> {
  const rule = judgeAddresseeByRule(text);
  if (rule.strength === "strong") return rule;
  // A short answer belongs only to the immediately preceding assistant question.
  // This routes speech, never grants permission or chooses a project itself.
  const recent = options.recent ?? [];
  const previous = recent[recent.length - 1]?.trim() ?? "";
  const shortAnswer = /^(?:对|是|是的|没错|不是|不对|否|第?[一二三123]个?|yes|no|(?:the )?(?:first|second|third)(?: one)?)$/i;
  const closedQuestion = /吗[？?。.!！]*$|对不对|是不是|是否|还是|哪(?:一)?个|which\b|\b(?:first|second|third)\b.*\bor\b|\b(?:is|are|do|did|would|should|can)\b.*\?$/i;
  const asking = /[？?]$|(?:吗|对不对)[。.!！]*$/u.test(previous);
  if (/^(?:助手|assistant)[：:]/i.test(previous) && asking && closedQuestion.test(previous)
      && shortAnswer.test(text.trim().replace(/[。.!！?？\s]+$/u, ""))) {
    return { addressed: true, strength: "strong", backend: "rule", reason: "reply_to_closed_question", complete: true };
  }
  if (!options.useJev) return rule;
  // 先看规则能否直接定案，再花一次 IPC 读设置：强规则命中时不该多付这份工。
  const config = await loadJevConfig();
  // 「启用判断模型」关闭 → 只用规则，不再发模型请求。
  // 分工：本开关管"用不用模型"，「接话判断」开关管"要不要判这句"；退回规则后
  // 仍受上层接话判断约束，不会变成无脑每句都答。
  // 读到 null 表示配置读失败（不是关闭）：保持既有行为，不让一次 IPC 失败静默
  // 改掉判定方式。
  if (config && !config.enabled) return rule;

  let data: EvaluateResponse | null = null;
  try {
    data = await askJev(text, options.recent ?? [], config);
  } catch (error) {
    console.debug("[voice] jev_unavailable", { error: String(error) });
    return rule;
  }
  if (!data || !data.ok || !data.results) return rule;

  const wake = noul(data, "wake_name");
  const addressed = noul(data, "addressed");
  const thirdParty = noul(data, "third_party");
  // 同一份响应里顺手取回「说完没有」：不额外花一次往返，正常句子零成本。
  const completeRaw = noul(data, "sentence_complete");
  const complete = completeRaw === null ? undefined : completeRaw > INCOMPLETE_NO;

  // 叫了名字 → 一定回应。
  if (wake !== null && wake >= WAKE_YES) {
    return { addressed: true, backend: "jev", reason: "jev:wake_name", strength: "strong", complete };
  }
  if (addressed !== null && addressed >= ADDRESSED_YES) {
    return { addressed: true, backend: "jev", reason: "jev:addressed>=0.7", strength: "strong", complete };
  }
  // 在跟别人说 → 只记录不出声。先看第三人在场证据，再看「不像在跟我说」。
  if (thirdParty !== null && thirdParty >= THIRD_PARTY_YES) {
    return { addressed: false, backend: "jev", reason: "jev:third_party>=0.5", strength: "strong", complete };
  }
  if (addressed !== null && addressed <= ADDRESSED_NO) {
    return { addressed: false, backend: "jev", reason: "jev:addressed<=0.35", strength: "strong", complete };
  }

  // 中间地带：保持规则结论（通常是在跟我说）。
  return { ...rule, complete };
}
