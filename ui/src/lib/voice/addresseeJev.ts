import { requestSidecarJson, resolveSidecarPort } from "../sidecar";
import { judgeAddresseeByRule, type AddresseeVerdict } from "./addressee";

type JudgeVerdict = "yes" | "no" | "uncertain";

interface EvaluateResponse {
  ok: boolean;
  elapsed_ms: number;
  thresholds: { no: number; yes: number };
  results: Record<string, { answer: Record<string, unknown>; verdict: JudgeVerdict | null }>;
}

/** 判定超时：超时就按「在跟我说」处理，宁可多答一句，也不要卡着不出声。 */
const JEV_TIMEOUT_MS = 2500;

async function askJev(text: string): Promise<EvaluateResponse | null> {
  const port = await resolveSidecarPort();
  const call = requestSidecarJson<EvaluateResponse>(port, "/judgment/evaluate", {
    method: "POST",
    body: { state: text, preset: "voice_addressee" },
  });
  return Promise.race([
    call,
    new Promise<null>((resolve) => {
      setTimeout(() => resolve(null), JEV_TIMEOUT_MS);
    }),
  ]);
}

/**
 * 接话判断（REQ-195）：规则先判，灰区再问 Jev。
 *
 * 顺序是先便宜后昂贵——规则能当场判死的（明确叫了别人、明确在提问）不再花
 * 0.8 秒问模型；只有「什么信号都没有」的句子才交给 Jev 读语义。
 *
 * 失败方向一律偏向「在跟我说」：Jev 没配、超时、报错、返回 uncertain，
 * 全部回落到规则结论（而规则在无信号时也判「在跟我说」）。助手可以多说一句，
 * 但绝不能因为一次判定失败就对用户沉默。
 */
export async function judgeAddressee(
  text: string,
  options: { useJev: boolean },
): Promise<AddresseeVerdict> {
  const rule = judgeAddresseeByRule(text);
  if (!options.useJev) return rule;
  // 规则已经给出明确结论，或者已经判出「跟别人说」——不必再问模型。
  if (!rule.addressed || rule.reason !== "default_answer") return rule;

  let data: EvaluateResponse | null = null;
  try {
    data = await askJev(text);
  } catch (error) {
    console.debug("[voice] jev_unavailable", { error: String(error) });
    return rule;
  }
  if (!data || !data.ok || !data.results) return rule;

  const wake = data.results.wake_name?.verdict ?? null;
  const addressed = data.results.addressed?.verdict ?? null;
  const thirdParty = data.results.third_party?.verdict ?? null;

  // 叫了名字 / 判定在对我说话 → 一定回应。
  if (wake === "yes" || addressed === "yes") {
    return { addressed: true, backend: "jev", reason: "jev:addressed" };
  }
  // 判定在跟别人说，且没有「在对我说话」的相反证据 → 沉默只记录。
  if (addressed === "no" || thirdParty === "yes") {
    return { addressed: false, backend: "jev", reason: "jev:third_party" };
  }
  // 全是 uncertain → 保持规则结论（在跟我说）。
  return rule;
}
