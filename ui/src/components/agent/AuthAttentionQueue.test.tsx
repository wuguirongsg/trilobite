import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { AuthAttentionQueue, type AuthAttentionItem } from "./AuthAttentionQueue";

const items: AuthAttentionItem[] = [
  {
    runId: "run-aaaa1111",
    conversationId: "c1",
    conversationLabel: "重构任务",
    auth: { requestId: "a1", name: "write_file", detail: "write src/a.ts" },
    port: 1234,
  },
  {
    runId: "run-bbbb2222",
    conversationId: "c2",
    conversationLabel: "调研任务",
    auth: { requestId: "a2", name: "delete_file", detail: "delete src/b.ts" },
    port: 1234,
  },
];

describe("AuthAttentionQueue", () => {
  it("renders every pending authorization without overwriting any", () => {
    const html = renderToStaticMarkup(
      <AuthAttentionQueue items={items} onResolved={() => undefined} />,
    );

    expect(html).toContain("write src/a.ts");
    expect(html).toContain("delete src/b.ts");
    expect(html).toContain("write_file");
    expect(html).toContain("delete_file");
    expect(html).toContain("重构任务");
    expect(html).toContain("调研任务");
  });

  it("renders nothing when there is no pending authorization", () => {
    expect(
      renderToStaticMarkup(<AuthAttentionQueue items={[]} onResolved={() => undefined} />),
    ).toBe("");
  });
});
