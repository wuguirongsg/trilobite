import { describe, expect, it } from "vitest";
import { judgeAddresseeByRule } from "./addressee";

/**
 * 回归用例全部来自真实使用场景（含截图里被误接的那两句）。
 *
 * 期望值不是拍脑袋：括号里是同一句在 TypeSafe Jev 上的实测分数，
 * 规则之所以要兜住它们，是因为模型在这些句子上给了高/中分却答错了。
 */
describe("接话判断：真实句子回归", () => {
  it("让屋里人弄空调不是对助手说（Jev 实测 addressed=0.84，判错）", () => {
    const verdict = judgeAddresseeByRule("把那个空调的温度开高一点吧。");
    expect(verdict.addressed).toBe(false);
    expect(verdict.reason).toContain("home_imperative");
  });

  it("「我们」+ 家庭事务是在跟家人商量（Jev 实测 0.66 落中间地带）", () => {
    const verdict = judgeAddresseeByRule("哎，那个我们今天的那个作业是怎么安排的？");
    expect(verdict.addressed).toBe(false);
    expect(verdict.reason).toContain("family_topic");
  });

  it("「我们周末去哪儿」也算家庭事务", () => {
    expect(judgeAddresseeByRule("我们周末去哪儿玩").addressed).toBe(false);
  });

  it("叫了别人优先于第二人称", () => {
    const verdict = judgeAddresseeByRule("老婆你把那个袋子拿过来");
    expect(verdict.addressed).toBe(false);
  });

  it("带「帮我」的家电指令仍算对助手说（Jev 实测 0.88）", () => {
    expect(judgeAddresseeByRule("帮我把灯关掉").addressed).toBe(true);
  });

  it("叫名字是强信号", () => {
    const verdict = judgeAddresseeByRule("小T，帮我看看现在几点");
    expect(verdict.addressed).toBe(true);
    expect(verdict.strength).toBe("strong");
  });

  it("明确请求词是强信号", () => {
    expect(judgeAddresseeByRule("查一下明天天气").strength).toBe("strong");
  });

  it("纯疑问降级为 weak，交给模型判（现在几点了 Jev 实测 0.76）", () => {
    expect(judgeAddresseeByRule("现在几点了").strength).toBe("weak");
  });

  it("自语交给模型判（今天好像要下雨 Jev 实测 0.09）", () => {
    expect(judgeAddresseeByRule("今天好像要下雨").strength).toBe("weak");
  });

  it("没有强信号的句子一律 weak，兜底仍偏向回答", () => {
    const verdict = judgeAddresseeByRule("这破系统又卡了");
    expect(verdict.strength).toBe("weak");
    expect(verdict.addressed).toBe(true);
  });
});

/**
 * 非中文句子：词表覆盖率有限，但绝不允许误判成「在跟我说」而抢话。
 * 括号里是同一句的 Jev 实测分数。
 */
describe("接话判断：英文/俄语", () => {
  it("英文要点名别人（Honey… third_party=0.59）", () => {
    const verdict = judgeAddresseeByRule("Honey, can you turn up the AC?");
    expect(verdict.addressed).toBe(false);
    expect(verdict.reason).toContain("third_party_address");
  });

  it("英文里的家电祈使句（turn up the AC）", () => {
    expect(judgeAddresseeByRule("Turn up the AC please").addressed).toBe(false);
  });

  it("英文提问交给模型（Hey, what time is it? 实测 0.76 → 应回答）", () => {
    const verdict = judgeAddresseeByRule("Hey, what time is it?");
    expect(verdict.strength).toBe("weak");
    expect(verdict.addressed).toBe(true);
  });

  it("英文自语交给模型（I think it is going to rain today. 实测 0.06 → 应沉默）", () => {
    const verdict = judgeAddresseeByRule("I think it is going to rain today.");
    expect(verdict.strength).toBe("weak");
    expect(verdict.reason).toBe("non_cjk_defer_to_model");
  });

  it("俄语交给模型，而不是伪装成「没命中默认答」", () => {
    const verdict = judgeAddresseeByRule("Сколько сейчас времени?");
    expect(verdict.strength).toBe("weak");
  });

  it("英文短语词能匹配（空格没有被剥掉）", () => {
    expect(judgeAddresseeByRule("Could you remind me tomorrow morning").addressed).toBe(true);
  });
});
