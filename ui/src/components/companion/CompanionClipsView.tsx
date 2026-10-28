import { useEffect, useRef } from "react";
import { Film, Shuffle } from "lucide-react";
import { COMPANION_CLIPS, type CompanionClip } from "./companionClips";

/**
 * 影片视图（REQ-158）。
 *
 * 挂件屏只有指腹大小，放不下播放器；所以「影片」页只负责随机挑一段，
 * 真正的播放放在展开后的工作台里。这里不自己选片——当前片段由窗口层持有，
 * 菜单轻点、导航点「影片」、点「换一条」共用同一套随机规则。
 */
export default function CompanionClips({ clip, onNext }: { clip: CompanionClip; onNext: () => void }) {
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    const el = videoRef.current;
    if (!el) return;
    // 自动播放可能被系统策略拦下（无手势、省电模式）：失败就留给用户按播放键。
    // 测试环境里 play() 不返回 Promise，所以按能力判断再挂 catch。
    const playback = el.play() as Promise<void> | undefined;
    if (playback && typeof playback.catch === "function") playback.catch(() => {});
  }, [clip.id]);

  return (
    <section className="flex h-full flex-col items-center justify-center gap-4 p-6" aria-label="影片">
      <div className="flex w-full max-w-3xl items-center gap-3">
        <Film size={16} className="shrink-0 text-on-surface-variant" aria-hidden="true" />
        <h2 className="text-sm font-semibold">随机影片</h2>
        <span className="truncate text-xs text-on-surface-variant">
          {clip.title} · {clip.durationLabel}
        </span>
        <button
          type="button"
          onClick={onNext}
          className="ml-auto flex shrink-0 items-center gap-1.5 rounded-md border border-outline-variant/40 px-2.5 py-1 text-xs transition-colors hover:bg-surface-container"
        >
          <Shuffle size={13} aria-hidden="true" />换一条
        </button>
      </div>
      <video
        key={clip.id}
        ref={videoRef}
        src={clip.src}
        controls
        autoPlay
        playsInline
        className="max-h-[70vh] w-full max-w-3xl rounded-xl bg-black"
      />
      <p className="text-xs text-on-surface-variant">
        共 {COMPANION_CLIPS.length} 段内置片段；点「换一条」或再从小屏菜单进一次都会重新随机。
      </p>
    </section>
  );
}
