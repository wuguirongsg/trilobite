import {
  APP_ARCHITECTURE_VERSION,
  APP_ITERATION_VERSION,
  APP_PRODUCT_VERSION,
  APP_VERSION,
} from "../generated/version";

/**
 * 品牌常量（可见层）。
 *
 * 内部标识（crate 名、bundle identifier、`~/.trilobite` 数据目录、包名）仍沿用
 * 旧名，用于保持数据目录与升级路径连续；界面展示统一走这里的常量。
 */
export const APP_NAME = "Trilobite";
export const APP_FULL_NAME = "Super Agent System";
export const APP_DISPLAY_SUBTITLE = "超级智能体系统";
export const APP_BADGE_PREFIX = "SA";

/** 完整版本，来自真源 version.json（见 scripts/version.mjs）。 */
export const APP_VERSION_STRING = APP_VERSION;
export const APP_VERSION_LABEL = `v${APP_VERSION}`;
export const APP_BADGE_LABEL = `${APP_BADGE_PREFIX} ${APP_VERSION}`;

/** 三段版本语义：架构.产品.迭代 */
export const APP_VERSION_PARTS = {
  architecture: APP_ARCHITECTURE_VERSION,
  product: APP_PRODUCT_VERSION,
  iteration: APP_ITERATION_VERSION,
} as const;
