import { expect, it, vi } from "vitest";
import type { VoiceConnection } from "./client";

const { fetchVoice } = vi.hoisted(() => ({ fetchVoice: vi.fn() }));
vi.mock("./client", () => ({ voiceFetch: fetchVoice, requestIdentity: (_c: unknown, id: string) => ({ request_id: id }) }));
import { VoiceDialogue } from "./dialogue";

it("changes sentence tone at PCM boundaries, clears on interruption, and ignores unheard or stale tones", async () => {
  const sources: { onended: (() => void) | null }[] = [];
  const context = {
    state: "running", currentTime: 0, destination: {},
    createBuffer: (_channels: number, length: number, rate: number) => ({
      duration: length / rate, getChannelData: () => new Float32Array(length),
    }),
    createBufferSource: () => {
      const source = { onended: null as (() => void) | null, connect() {}, start() {}, stop() {}, disconnect() {}, buffer: null };
      sources.push(source);
      return source;
    },
  };
  let send!: (event: object) => void;
  fetchVoice.mockImplementation(async (_c: unknown, path: string, body: { request_id: string }) => {
    if (path !== "/dialogue") return new Response('{"accepted":true}');
    return new Response(new ReadableStream({ start(controller) {
      send = (event) => controller.enqueue(new TextEncoder().encode(JSON.stringify({ request_id: body.request_id, ...event }) + "\n"));
    } }));
  });
  const tone = vi.fn();
  const dialogue = new VoiceDialogue({ port: 123, window_id: "companion-control", token: "voice" } as VoiceConnection,
    context as unknown as AudioContext, { onState: vi.fn(), onPlaying: vi.fn(), onText: vi.fn(), onError: vi.fn(), onSpeechTone: tone });
  const reply = dialogue.reply("解释一下");
  try {
    await vi.waitFor(() => expect(send).toBeDefined());
    const sentence = (segment: number, speechTone: string) => send({ type: "sentence", segment, tone: speechTone, text: "本句讲解。" });
    const audio = (segment: number) => send({ type: "audio", segment, pcm: "AQACAA==", sample_rate: 24000 });
    sentence(1, "认真");
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(tone).not.toHaveBeenCalledWith("认真"); // Text without audio cannot change the speaking face.
    audio(1);
    await vi.waitFor(() => expect(tone).toHaveBeenLastCalledWith("认真"));
    sentence(2, "惊喜"); audio(2);
    await vi.waitFor(() => expect(sources).toHaveLength(2));
    expect(tone).not.toHaveBeenCalledWith("惊喜"); // Network read-ahead must not move the face ahead.
    sources[0].onended?.();
    expect(tone).toHaveBeenLastCalledWith("惊喜");
    sources[1].onended?.();
    expect(tone).toHaveBeenLastCalledWith(null);
    // Underflow inside the same sentence restores its tone when the next chunk plays.
    audio(2);
    await vi.waitFor(() => expect(sources).toHaveLength(3));
    expect(tone).toHaveBeenLastCalledWith("惊喜");
    sentence(3, "疑问"); audio(3);
    await vi.waitFor(() => expect(sources).toHaveLength(4));
    const stale = sources[2].onended!;
    dialogue.interrupt();
    expect(tone).toHaveBeenLastCalledWith(null);
    stale();
    expect(tone).not.toHaveBeenCalledWith("疑问");
    await reply;
  } finally { dialogue.stop(); }
});
