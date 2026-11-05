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
export async function judgeAddressee(
  text: string,
  options: { useJev: boolean; recent?: string[] },
): Promise<AddresseeVerdict> {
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

  // 叫了名字 → 一定回应。
  if (wake !== null && wake >= WAKE_YES) {
    return { addressed: true, backend: "jev", reason: "jev:wake_name", strength: "strong" };
  }
  if (addressed !== null && addressed >= ADDRESSED_YES) {
    return { addressed: true, backend: "jev", reason: "jev:addressed>=0.7", strength: "strong" };
  }
  // 在跟别人说 → 只记录不出声。先看第三人在场证据，再看「不像在跟我说」。
  if (thirdParty !== null && thirdParty >= THIRD_PARTY_YES) {
    return { addressed: false, backend: "jev", reason: "jev:third_party>=0.5", strength: "strong" };
  }
  if (addressed !== null && addressed <= ADDRESSED_NO) {
    return { addressed: false, backend: "jev", reason: "jev:addressed<=0.35", strength: "strong" };
  }

  // 中间地带：保持规则结论（通常是在跟我说）。
  return rule;
}
