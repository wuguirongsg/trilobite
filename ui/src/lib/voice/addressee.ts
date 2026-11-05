/**
 * 「这句话是不是对我说」的本地规则判定。
 *
 * 服务于两处：打断后决定「接着上一话题说」还是「回答新问题」（REQ-194），
 * 以及正常开口前的接话闸门（REQ-195）。
 *
 * 设计取舍（依据真实判定数据校准）：
 * - 规则只负责**强信号**：叫了名字、叫了别人、明确的请求、「我们」+家庭事务、
 *   让屋里人弄家电的祈使句。这些不需要问模型。
 * - 其余一律标 weak 交给可替换后端（TypeSafe Jev）读语义；纯疑问**不再是**必答理由
 *   ——「我们今天的作业怎么安排」正是被「怎么」误判成在对它说的。
 * - 没有强信号且模型也拿不准时，兜底为「对它说」：漏答比多答更让人恼火。
 */

/** 命中即认为是叫它（含常见同音近音，ASR 常把小 T 转成别的字）。 */
const WAKE_TOKENS = ["小t", "小提", "晓t", "晓提", "小踢", "小铁"];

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

/** 疑问语气：只是「可能在问我」，不足以下结论，交给模型。 */
const QUESTION_TOKENS = ["吗", "什么", "怎么", "几点", "多少", "多久", "是不是", "能不能", "可不可以", "为什么", "哪"];

/** 明显在对第三个人说话：称呼 + 家务/转述动作。 */
const THIRD_PARTY_ADDRESS = ["老婆", "老公", "妈妈", "爸", "妈", "孩子", "儿子", "女儿", "亲爱的", "宝贝"];
const THIRD_PARTY_ACTION = ["拿过来", "递", "收一下", "洗", "买", "做", "去", "过来", "吃饭", "睡", "接一下", "放下"];

/** 「我们」里通常不包括助手——配合家庭事务词，就是在跟家里人商量。 */
const COLLECTIVE_TOKENS = ["我们", "咱们", "咱家"];
const FAMILY_TOPIC_TOKENS = [
  "作业",
  "安排",
  "周末",
  "孩子",
  "儿子",
  "女儿",
  "做饭",
  "买菜",
  "家务",
  "接孩子",
  "去哪儿",
  "出去玩",
  "晚饭",
  "明天早上",
];

/** 屋里的家电/物理对象：让屋里人去弄这些，不是在叫助手（它也控制不了）。 */
const HOME_OBJECT_TOKENS = [
  "空调",
  "灯",
  "电视",
  "窗帘",
  "窗户",
  "门",
  "洗衣机",
  "微波炉",
  "热水器",
  "风扇",
  "暖气",
  "被子",
  "垃圾",
  "快递",
  "水龙头",
  "冰箱",
  "扫地",
  "拖地",
];

/** 出现这些词要先把「他/她」的中性用法剔掉，否则「其他」会被当成第三人称。 */
const NEUTRAL_HE_TA = ["其他", "其它", "他乡"];

export type JudgeBackend = "rule" | "jev";

/** strong = 规则已能定论，不必再问模型；weak = 需要模型读语义。 */
export type JudgeStrength = "strong" | "weak";

export interface AddresseeVerdict {
  /** true = 这句话是对语音助手说的，应回答；false = 旁听，不出声。 */
  addressed: boolean;
  /** 给出结论的后端，便于日志里看清是谁判的。 */
  backend: JudgeBackend;
  /** 命中的规则名，写进日志便于复核。 */
  reason: string;
  /** 结论强度：weak 表示应当继续问模型。 */
  strength: JudgeStrength;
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

const answer = (reason: string): AddresseeVerdict => ({
  addressed: true,
  backend: "rule",
  reason,
  strength: "strong",
});

const silent = (reason: string): AddresseeVerdict => ({
  addressed: false,
  backend: "rule",
  reason,
  strength: "strong",
});

const unsure = (reason: string): AddresseeVerdict => ({
  addressed: true,
  backend: "rule",
  reason,
  strength: "weak",
});

/**
 * 规则判定：是不是在对语音助手说话。
 *
 * 顺序从「最强信号」到「最弱」，最后兜底为 true（宁答勿漏）。
 */
export function judgeAddresseeByRule(text: string): AddresseeVerdict {
  const t = normalize(text);
  if (!t) return unsure("empty");

  const wake = containsAny(t, WAKE_TOKENS);
  if (wake) return answer(`wake:${wake}`);

  const third = countThirdParty(t);
  // 明确叫了另一个人：即使句子里有「你」，那个「你」也是指这个人。
  // 这条必须排在第二人称之前，否则「老婆你把袋子拿过来」会被当成在跟它说话。
  if (third.address) return silent(`third_party_address:${third.address}`);

  const secondPerson = containsAny(t, SECOND_PERSON_TOKENS);
  const request = containsAny(t, REQUEST_TOKENS);
  const question = containsAny(t, QUESTION_TOKENS);

  // 「我们 + 家庭事务」→ 在跟家里人商量，不是在问它。
  if (!secondPerson) {
    const collective = containsAny(t, COLLECTIVE_TOKENS);
    const family = collective ? containsAny(t, FAMILY_TOPIC_TOKENS) : null;
    if (collective && family) return silent(`family_topic:${collective}+${family}`);
  }

  // 第二人称 + 请求/疑问 → 明确在跟它说话。
  if (secondPerson && (request || question)) {
    return answer(`second_person+${request ? "request" : "question"}`);
  }

  // 明确的请求指令（不带第二人称也算），例如「查一下明天天气」。
  if (request) return answer(`request:${request}`);

  // 只有家务动作、没有称呼也没有请求词的，是在跟屋里的人说。
  if (third.action && !secondPerson && !question) {
    return silent(`third_party_action:${third.action}`);
  }

  // 让屋里的人去弄家电（「把那个空调的温度开高一点吧」）：没称呼、没请求词，
  // 助手也控制不了家电 —— 这不是对助手说的。
  const home = containsAny(t, HOME_OBJECT_TOKENS);
  if (home && t.includes("把") && !secondPerson && !request) {
    return silent(`home_imperative:${home}`);
  }

  // 纯疑问只说明「可能在问我」，不足以下结论 —— 交给模型。
  if (question) return unsure(`question:${question}`);

  return unsure("default_answer");
}
