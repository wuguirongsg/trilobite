import { requestSidecarJson, resolveSidecarPort } from "../sidecar";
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
 * 「这句说完没有」的门槛，比接话判定更严。
 *
 * 两个方向的代价不对等：把说完的句子当成没说完，用户要干等好几秒才听到回答，
 * 每一句都可能踩；把没说完的当成说完，最多回到今天的问题（抢答 + 后半被丢）。
 * 所以只有模型相当确定「没落地」（<=0.25）才挂起，灰区一律当成说完了。
 */
const INCOMPLETE_NO = 0.25;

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

async function askJev(text: string, recent: string[]): Promise<EvaluateResponse | null> {
  const port = await resolveSidecarPort();
  const call = requestSidecarJson<EvaluateResponse>(port, "/judgment/evaluate", {
    method: "POST",
    // recent 是「前几句」那一列，服务端单独放，不拼进 state 的「这句话」里。
    body: { state: text, preset: "voice_addressee", recent },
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
  if (!options.useJev || rule.strength === "strong") return rule;

  let data: EvaluateResponse | null = null;
  try {
    data = await askJev(text, options.recent ?? []);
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
