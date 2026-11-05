/**
 * 插话「是不是对我说」的本地规则判定。
 *
 * 只服务一个场景：用户打断播报后，先判这句插话的指向，再决定是回答新问题
 * 还是接着上一话题继续说（REQ-194）。
 *
 * 设计取舍：
 * - 默认偏向「是对我说的」。漏答比多答更让人恼火，规则判不准时宁可接一句话。
 * - 只用本地词表，零延迟零外传。真正的语义判断留给可替换的后端（TypeSafe Jev），
 *   两者实现同一 {@link AddresseeJudge} 形状，切换不影响续说逻辑。
 */

/** 命中即认为是叫它（含常见同音近音，ASR 常把小 T 转成别的字）。 */
const WAKE_TOKENS = ["小t", "小t", "小提", "晓t", "晓提", "小踢", "小铁", "小小t"];

/** 第二人称/请求语气。 */
const SECOND_PERSON_TOKENS = ["你", "您", "帮我", "给我", "替我", "麻烦", "拜托"];

/** 明确的请求动词（不带第二人称也可能是在对它下指令，例如「查一下明天天气」）。 */
const REQUEST_TOKENS = [
  "查",
  "搜",
  "打开",
  "关掉",
  "关上",
  "播放",
  "暂停",
  "翻译",
  "提醒",
  "记一下",
  "记下",
  "看一下",
  "看下",
  "说下",
  "说说",
  "念一下",
  "念下",
  "算一下",
  "算算",
  "定个",
  "设个",
];

/** 疑问语气。注意「呢」单独出现常是自语（“我的钥匙呢”），不单列为强信号。 */
const QUESTION_TOKENS = ["吗", "什么", "怎么", "几点", "多少", "多久", "是不是", "能不能", "可不可以", "为什么", "哪"];

/** 明显在对第三个人说话：称呼 + 家务/转述动作。 */
const THIRD_PARTY_ADDRESS = ["老婆", "老公", "妈妈", "爸", "妈", "孩子", "儿子", "女儿", "亲爱的", "宝贝"];
const THIRD_PARTY_ACTION = ["拿过来", "递", "收一下", "洗", "买", "做", "去", "过来", "吃饭", "睡", "接一下", "放下"];

/** 出现这些词要先把「他/她」的中性用法剔掉，否则「其他」会被当成第三人称。 */
const NEUTRAL_HE_TA = ["其他", "其它", "他乡"];

export type JudgeBackend = "rule" | "jev";

export interface AddresseeVerdict {
  /** true = 这句话是对语音助手说的，应回答；false = 旁听插话，可续说。 */
  addressed: boolean;
  /** 给出结论的后端，便于在面板上看清是谁判的。 */
  backend: JudgeBackend;
  /** 命中的规则名，写进日志便于复核。 */
  reason: string;
}

export type AddresseeJudge = (
  text: string,
  context?: { recentTurns?: string[] },
) => AddresseeVerdict | Promise<AddresseeVerdict>;

function normalize(text: string): string {
  return (text ?? "")
    .toLowerCase()
    .replace(/[\s，。！？、,.!?~…]+/g, "")
    .trim();
}

function containsAny(text: string, tokens: readonly string[]): string | null {
  for (const token of tokens) {
    if (text.includes(token)) return token;
  }
  return null;
}

function countThirdParty(text: string): { address: string | null; action: string | null } {
  let stripped = text;
  for (const neutral of NEUTRAL_HE_TA) {
    stripped = stripped.split(neutral).join("");
  }
  return {
    address: containsAny(stripped, THIRD_PARTY_ADDRESS),
    action: containsAny(stripped, THIRD_PARTY_ACTION),
  };
}

/**
 * 规则判定：是不是在对语音助手说话。
 *
 * 判定顺序刻意从「最强信号」到「最弱」，最后兜底为 true（宁答勿漏）。
 */
export function judgeAddresseeByRule(text: string): AddresseeVerdict {
  const t = normalize(text);
  if (!t) {
    return { addressed: true, backend: "rule", reason: "empty" };
  }

  const wake = containsAny(t, WAKE_TOKENS);
  if (wake) {
    return { addressed: true, backend: "rule", reason: `wake:${wake}` };
  }

  const third = countThirdParty(t);

  // 明确叫了另一个人（老婆/妈/孩子…）：即使句子里有「你」，那个「你」也是指这个人，
  // 不是指助手。这一条必须排在第二人称之前，否则「老婆你把袋子拿过来」会被误判为在跟它说话。
  if (third.address) {
    return { addressed: false, backend: "rule", reason: `third_party_address:${third.address}` };
  }

  const secondPerson = containsAny(t, SECOND_PERSON_TOKENS);
  const request = containsAny(t, REQUEST_TOKENS);
  const question = containsAny(t, QUESTION_TOKENS);

  // 「把袋子拿过来」这种只有家务动作、没有称呼也没有请求动词的，是在跟屋里的人说。
  if (third.action && !secondPerson && !request && !question) {
    return { addressed: false, backend: "rule", reason: `third_party_action:${third.action}` };
  }

  // 有第二人称 + （请求或疑问）→ 基本可以认定是在对它说话。
  if (secondPerson && (request || question)) {
    return { addressed: true, backend: "rule", reason: `second_person+${request ? "request" : "question"}` };
  }

  // 纯疑问 → 大概率是在问它。
  if (question) {
    return { addressed: true, backend: "rule", reason: `question:${question}` };
  }

  // 明确的请求动词（不带第二人称也算），例如「查一下明天天气」。
  if (request) {
    return { addressed: true, backend: "rule", reason: `request:${request}` };
  }

  // 拿不准 → 偏向回答。
  return { addressed: true, backend: "rule", reason: "default_answer" };
}
