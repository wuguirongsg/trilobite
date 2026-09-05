import { resolveSidecarPort, sidecarUrl } from "../sidecar";
import type { SkillInfo } from "./types";

let skillListCache: SkillInfo[] | null = null;

export async function fetchSkills(vaultPath: string): Promise<SkillInfo[]> {
  const port = await resolveSidecarPort();
  const url = sidecarUrl(port, `/skills?vault_path=${encodeURIComponent(vaultPath)}`);
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`Failed to fetch skills: ${resp.status}`);
  }
  const data = await resp.json();
  skillListCache = data;
  return data;
}

export function getCachedSkills(): SkillInfo[] {
  return skillListCache ?? [];
}

export function getEnabledSkillIds(): string[] {
  return getCachedSkills().filter((s) => s.enabled).map((s) => s.id);
}

export async function toggleSkill(skillId: string, enabled: boolean, vaultPath: string): Promise<void> {
  const port = await resolveSidecarPort();
  const url = sidecarUrl(port, `/skills/${encodeURIComponent(skillId)}/toggle`);
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ vault_path: vaultPath, enabled }),
  });
  if (!resp.ok) {
    throw new Error(`Failed to toggle skill: ${resp.status}`);
  }
  if (skillListCache) {
    const entry = skillListCache.find((s) => s.id === skillId);
    if (entry) entry.enabled = enabled;
  }
}

export async function createSkill(
  vaultPath: string,
  id: string,
  name: string,
  description: string,
  content: string = "",
): Promise<SkillInfo> {
  const port = await resolveSidecarPort();
  const url = sidecarUrl(port, "/skills/create");
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ vault_path: vaultPath, id, name, description, content }),
  });
  if (!resp.ok) {
    const detail = await resp.json().catch(() => ({}));
    throw new Error(detail?.detail ?? `Failed to create skill: ${resp.status}`);
  }
  return resp.json();
}

export async function updateSkill(
  skillId: string,
  vaultPath: string,
  content: string,
): Promise<SkillInfo> {
  const port = await resolveSidecarPort();
  const url = sidecarUrl(port, `/skills/${encodeURIComponent(skillId)}`);
  const resp = await fetch(url, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ vault_path: vaultPath, content }),
  });
  if (!resp.ok) {
    const detail = await resp.json().catch(() => ({}));
    throw new Error(detail?.detail ?? `Failed to update skill: ${resp.status}`);
  }
  return resp.json();
}

export async function deleteSkill(skillId: string, vaultPath: string): Promise<void> {
  const port = await resolveSidecarPort();
  const url = sidecarUrl(port, `/skills/${encodeURIComponent(skillId)}?vault_path=${encodeURIComponent(vaultPath)}`);
  const resp = await fetch(url, { method: "DELETE" });
  if (!resp.ok) {
    const detail = await resp.json().catch(() => ({}));
    throw new Error(detail?.detail ?? `Failed to delete skill: ${resp.status}`);
  }
}

export async function installSkills(
  githubUrl: string,
  vaultPath: string,
  skillIds?: string[],
): Promise<SkillInfo[]> {
  const port = await resolveSidecarPort();
  const url = sidecarUrl(port, "/skills/install");
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ vault_path: vaultPath, github_url: githubUrl, skill_ids: skillIds }),
  });
  if (!resp.ok) {
    const detail = await resp.json().catch(() => ({}));
    throw new Error(detail?.detail ?? `Failed to install: ${resp.status}`);
  }
  return resp.json();
}

export function clearCache(): void {
  skillListCache = null;
}
