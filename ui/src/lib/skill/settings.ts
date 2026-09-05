import { resolveSidecarPort, sidecarUrl } from "../sidecar";
import type { SkillContent } from "./types";

export async function fetchSkillContent(skillId: string, vaultPath: string): Promise<SkillContent> {
  const port = await resolveSidecarPort();
  const url = sidecarUrl(port, `/skills/${encodeURIComponent(skillId)}?vault_path=${encodeURIComponent(vaultPath)}`);
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`Failed to fetch skill content: ${resp.status}`);
  }
  return resp.json();
}
