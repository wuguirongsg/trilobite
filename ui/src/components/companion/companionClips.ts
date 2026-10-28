import clipFeb12 from "../../assets/companion-clips/companion-clip-feb12.mp4";
import clipJan16 from "../../assets/companion-clips/companion-clip-jan16.mp4";
import clipMoonbox from "../../assets/companion-clips/companion-clip-moonbox.mp4";

/**
 * 内置短片清单（REQ-158）。
 *
 * 片子来自用户的影片目录，压到 640 边以内后随 UI 一起打包：
 * 挂件屏幕上的「影片」页只需随机挑一段交给工作台播放，不依赖本地路径或外部服务。
 * 清单是纯数据，随机规则放在下面的纯函数里，单测可以直接跑。
 */
export interface CompanionClip {
  id: string;
  /** 播放器上显示的名字，取自原片名。 */
  title: string;
  /** 打包后的资源地址（由 Vite 解析）。 */
  src: string;
  /** 原片时长提示，给播放器下方的说明用。 */
  durationLabel: string;
}

export const COMPANION_CLIPS: CompanionClip[] = [
  { id: "moonbox", title: "大话西游之月光宝盒", src: clipMoonbox, durationLabel: "22 秒" },
  { id: "feb12", title: "2月12日", src: clipFeb12, durationLabel: "2 秒" },
  { id: "jan16", title: "1月16日", src: clipJan16, durationLabel: "5 秒" },
];

/**
 * 随机挑一段；给了 excludeId 时避开它，免得连点两次放到同一段。
 *
 * 清单为空返回 null，交给调用方保持现状；随机源可注入，测试不赌概率。
 */
export function pickRandomClip(
  clips: CompanionClip[] = COMPANION_CLIPS,
  excludeId?: string,
  random: () => number = Math.random,
): CompanionClip | null {
  if (clips.length === 0) return null;
  if (clips.length === 1) return clips[0];
  const candidates = excludeId ? clips.filter((clip) => clip.id !== excludeId) : clips;
  // 三条清单里剔掉一条后不会为空；这里仍兜一次，防止调用方传入重复 id 的清单。
  if (candidates.length === 0) return clips[0];
  const roll = random();
  const index = Number.isFinite(roll) ? Math.min(candidates.length - 1, Math.max(0, Math.floor(roll * candidates.length))) : 0;
  return candidates[index];
}
