/** Runtime-only mapping. Palette derivation stays in the build-time packs module. */
export type A2uiStyleProfile = "neutral" | "editorial" | "technical" | "playful";

const STYLE_PROFILES: Record<string, A2uiStyleProfile> = {
  neutral: "neutral",
  editorial: "editorial",
  celebratory: "playful",
  serious: "editorial",
  nature: "neutral",
  technical: "technical",
  urgent: "technical",
  playful: "playful",
  calm: "neutral",
  premium: "editorial",
};

export function styleProfileForTheme(themeId: string): A2uiStyleProfile {
  return STYLE_PROFILES[themeId] ?? "neutral";
}
