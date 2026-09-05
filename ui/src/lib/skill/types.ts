export interface SkillInfo {
  id: string;
  name: string;
  version: string;
  description: string;
  source: "builtin" | "vault";
  enabled: boolean;
}

export interface SkillContent extends SkillInfo {
  content: string;
}
