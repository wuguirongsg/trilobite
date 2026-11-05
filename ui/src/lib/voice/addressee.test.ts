import { describe, expect, it } from "vitest";

import { judgeAddresseeByRule } from "./addressee";

describe("judgeAddresseeByRule", () => {
  it("叫了名字就认为在对它说话", () => {
    expect(judgeAddresseeByRule("小T，帮我看下现在几点了").addressed).toBe(true);
    expect(judgeAddresseeByRule("小提几点").addressed).toBe(true);
  });

  it("称呼家里人时判为旁听，即使句子里有「你」", () => {
    // 「你」在这里指老婆，不是指助手——这条排序错了就会把续说变成抢话。
    expect(judgeAddresseeByRule("老婆你把那个袋子拿过来").addressed).toBe(false);
    expect(judgeAddresseeByRule("妈，帮我把这个打开").addressed).toBe(false);
  });

  it("只有家务动作、没有称呼也没请求动词时判为旁听", () => {
    expect(judgeAddresseeByRule("把这个袋子拿过来").addressed).toBe(false);
  });

  it("第二人称加请求或疑问判为在对它说话", () => {
    expect(judgeAddresseeByRule("你帮我看下这个文件是不是最新版").addressed).toBe(true);
    expect(judgeAddresseeByRule("你能不能说明天天气").addressed).toBe(true);
  });

  it("不带第二人称的明确请求也判为在对它说话", () => {
    expect(judgeAddresseeByRule("查一下明天天气").addressed).toBe(true);
  });

  it("拿不准时偏向回答，避免漏答", () => {
    expect(judgeAddresseeByRule("这破系统又卡了").addressed).toBe(true);
    expect(judgeAddresseeByRule("那后来呢").addressed).toBe(true);
    expect(judgeAddresseeByRule("").addressed).toBe(true);
  });

  it("把「其他/其它」里的「他」当中性用法，不算第三人称", () => {
    expect(judgeAddresseeByRule("其他东西先别动").addressed).toBe(true);
  });

  it("每次判定都带可复核的理由", () => {
    expect(judgeAddresseeByRule("老婆你把那个袋子拿过来").reason).toBe("third_party_address:老婆");
    expect(judgeAddresseeByRule("小T，几点了").reason).toBe("wake:小t");
  });
});
