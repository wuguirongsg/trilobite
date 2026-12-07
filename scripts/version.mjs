#!/usr/bin/env node
/**
 * Trilobite（系统定位：Super Agent System / 超级智能体系统）版本真源工具。
 *
 * 真源：仓库根目录 version.json
 *   { "architecture": 0, "product": 4, "iteration": 2 }  ->  完整版本 0.4.2
 *   - architecture：架构版本，由用户决定，只有用户明确要求才改
 *   - product     ：产品版本，重大产品功能变更时 +1，需用户确认
 *   - iteration   ：迭代修复版本，由智能体在每次代码类交付后自行 +1
 *
 * 派生位置（sync 写入，check 校验）：
 *   package.json / ui/package.json / src-tauri/tauri.conf.json
 *   src-tauri/Cargo.toml / sidecar/pyproject.toml
 *   ui/src/generated/version.ts（构建期常量，UI 不再依赖运行时 getVersion）
 *
 * 用法：
 *   node scripts/version.mjs show
 *   node scripts/version.mjs sync
 *   node scripts/version.mjs check
 *   node scripts/version.mjs bump [--iteration|--product|--architecture] [--to X.Y.Z]
 *   通用参数：--root <dir>（默认仓库根，便于测试）
 *
 * 退出码：check 发现漂移或参数非法时为 1。
 */
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const SCRIPT_DIR = dirname(fileURLToPath(import.meta.url));
const DEFAULT_ROOT = resolve(SCRIPT_DIR, "..");

const SOURCE_FILE = "version.json";
const GENERATED_TS = "ui/src/generated/version.ts";
const VERSION_PATTERN = /^[0-9]+\.[0-9]+\.[0-9]+$/;

function readSourceVersion(root) {
  const path = join(root, SOURCE_FILE);
  if (!existsSync(path)) {
    throw new Error(`缺少版本真源文件：${path}`);
  }
  const raw = JSON.parse(readFileSync(path, "utf8"));
  const architecture = raw.architecture;
  const product = raw.product;
  const iteration = raw.iteration;
  for (const [key, value] of [
    ["architecture", architecture],
    ["product", product],
    ["iteration", iteration],
  ]) {
    if (!Number.isInteger(value) || value < 0) {
      throw new Error(`${SOURCE_FILE} 的 ${key} 必须是非负整数，实际为 ${JSON.stringify(value)}`);
    }
  }
  return { architecture, product, iteration };
}

function formatVersion(parts) {
  return `${parts.architecture}.${parts.product}.${parts.iteration}`;
}

function parseVersion(value) {
  if (!VERSION_PATTERN.test(value)) {
    throw new Error(`版本号必须是 X.Y.Z 三段数字，实际为 ${JSON.stringify(value)}`);
  }
  const [architecture, product, iteration] = value.split(".").map((item) => Number(item));
  return { architecture, product, iteration };
}

function generatedTs(parts) {
  const version = formatVersion(parts);
  return [
    "// 此文件由 scripts/version.mjs 生成，请勿手动修改。",
    "// 真源：仓库根目录 version.json",
    `export const APP_VERSION = "${version}";`,
    `export const APP_ARCHITECTURE_VERSION = ${parts.architecture};`,
    `export const APP_PRODUCT_VERSION = ${parts.product};`,
    `export const APP_ITERATION_VERSION = ${parts.iteration};`,
    "",
  ].join("\n");
}

/** 每个派生目标：读取当前声明值的一对正则，捕获组 1 保留前缀、组 2 保留后缀。 */
const TARGETS = [
  {
    path: "package.json",
    pattern: /("version"\s*:\s*")[^"]*(")/,
    hint: 'package.json 顶层 "version"',
  },
  {
    path: "ui/package.json",
    pattern: /("version"\s*:\s*")[^"]*(")/,
    hint: 'ui/package.json 顶层 "version"',
  },
  {
    path: "src-tauri/tauri.conf.json",
    pattern: /("version"\s*:\s*")[^"]*(")/,
    hint: 'src-tauri/tauri.conf.json 顶层 "version"',
  },
  {
    path: "src-tauri/Cargo.toml",
    pattern: /(^\[package\][\s\S]*?^version\s*=\s*")[^"]*(")/m,
    hint: "src-tauri/Cargo.toml [package] version",
  },
  {
    path: "sidecar/pyproject.toml",
    pattern: /(^\[project\][\s\S]*?^version\s*=\s*")[^"]*(")/m,
    hint: "sidecar/pyproject.toml [project] version",
  },
];

function readDeclared(root, target) {
  const path = join(root, target.path);
  if (!existsSync(path)) return { state: "missing", value: null, path };
  const text = readFileSync(path, "utf8");
  const match = text.match(target.pattern);
  if (!match) return { state: "unrecognized", value: null, path };
  const start = match.index + match[1].length;
  const value = text.slice(start, start + (match[0].length - match[1].length - match[2].length));
  return { state: "ok", value, path, text, match };
}

/**
 * 归一换行：Windows 上 Git 按 core.autocrlf 检出为 CRLF，而生成内容固定用 LF。
 * 校验只关心「内容是否漂移」，换行差异属于检出配置，不该被报成版本不一致；
 * 真正的版本号写错仍然会在这里被比对出来。
 */
function normalizeEol(text) {
  return text.replace(/\r\n/g, "\n");
}

function collectDrift(root, parts) {
  const expected = formatVersion(parts);
  const drift = [];
  for (const target of TARGETS) {
    const declared = readDeclared(root, target);
    if (declared.state !== "ok") {
      drift.push(`${target.hint}：${declared.state === "missing" ? "文件缺失" : "未找到版本字段"}`);
      continue;
    }
    if (declared.value !== expected) {
      drift.push(`${target.hint}：${declared.value} ≠ ${expected}`);
    }
  }
  const tsPath = join(root, GENERATED_TS);
  if (!existsSync(tsPath)) {
    drift.push(`${GENERATED_TS}：缺失`);
  } else if (normalizeEol(readFileSync(tsPath, "utf8")) !== normalizeEol(generatedTs(parts))) {
    drift.push(`${GENERATED_TS}：内容与真源不一致`);
  }
  return drift;
}

function syncTargets(root, parts) {
  const expected = formatVersion(parts);
  const changed = [];
  for (const target of TARGETS) {
    const declared = readDeclared(root, target);
    if (declared.state !== "ok") {
      throw new Error(`${target.hint} 无法写入：${declared.state === "missing" ? "文件缺失" : "未找到版本字段"}`);
    }
    if (declared.value === expected) continue;
    const start = declared.match.index + declared.match[1].length;
    const end = start + (declared.match[0].length - declared.match[1].length - declared.match[2].length);
    const next = declared.text.slice(0, start) + expected + declared.text.slice(end);
    writeFileSync(declared.path, next, "utf8");
    changed.push(`${target.path}：${declared.value} → ${expected}`);
  }
  const tsPath = join(root, GENERATED_TS);
  const tsContent = generatedTs(parts);
  const current = existsSync(tsPath) ? readFileSync(tsPath, "utf8") : null;
  // 只有内容真的不同才重写：CRLF 检出不是漂移，重写会把纯换行差异变成真实改动。
  if (current === null || normalizeEol(current) !== normalizeEol(tsContent)) {
    mkdirSync(dirname(tsPath), { recursive: true });
    writeFileSync(tsPath, tsContent, "utf8");
    changed.push(`${GENERATED_TS}：已重新生成`);
  }
  return changed;
}

function writeSourceVersion(root, parts) {
  const path = join(root, SOURCE_FILE);
  const content = `{\n  "architecture": ${parts.architecture},\n  "product": ${parts.product},\n  "iteration": ${parts.iteration}\n}\n`;
  writeFileSync(path, content, "utf8");
}

function parseArgs(argv) {
  const options = { command: argv[0] ?? "show", root: DEFAULT_ROOT, channel: "iteration", to: null };
  for (let index = 1; index < argv.length; index += 1) {
    const token = argv[index];
    if (token === "--root") {
      options.root = resolve(argv[++index] ?? ".");
    } else if (token === "--product") {
      options.channel = "product";
    } else if (token === "--architecture") {
      options.channel = "architecture";
    } else if (token === "--iteration") {
      options.channel = "iteration";
    } else if (token === "--to") {
      options.to = argv[++index] ?? null;
    } else if (token === "--help" || token === "-h") {
      options.command = "help";
    } else {
      throw new Error(`未知参数：${token}`);
    }
  }
  return options;
}

function nextVersion(current, options) {
  if (options.to) return parseVersion(options.to.trim().replace(/^v/i, ""));
  if (options.channel === "architecture") {
    return { architecture: current.architecture + 1, product: 0, iteration: 0 };
  }
  if (options.channel === "product") {
    return { architecture: current.architecture, product: current.product + 1, iteration: 0 };
  }
  return { ...current, iteration: current.iteration + 1 };
}

const HELP = `Trilobite 版本工具

  node scripts/version.mjs show                     显示真源与完整版本
  node scripts/version.mjs sync                     把真源同步到所有派生位置
  node scripts/version.mjs check                    校验派生位置是否与真源一致（漂移则退出码 1）
  node scripts/version.mjs bump                     迭代版本 +1 并同步
  node scripts/version.mjs bump --product           产品版本 +1（迭代归零），需用户确认
  node scripts/version.mjs bump --architecture      架构版本 +1（产品/迭代归零），由用户决定
  node scripts/version.mjs bump --to 0.4.7          直接设定完整版本并同步

  通用参数：--root <dir>（默认仓库根，便于测试）
`;

function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.command === "help") {
    process.stdout.write(HELP);
    return 0;
  }
  const current = readSourceVersion(options.root);
  const version = formatVersion(current);

  if (options.command === "show") {
    process.stdout.write(
      `${version}\n架构 ${current.architecture} · 产品 ${current.product} · 迭代 ${current.iteration}\n`,
    );
    return 0;
  }

  if (options.command === "sync") {
    const changed = syncTargets(options.root, current);
    process.stdout.write(
      changed.length === 0
        ? `${version} 已一致，无需写入。\n`
        : `${version} 已同步：\n${changed.map((line) => `  - ${line}`).join("\n")}\n`,
    );
    return 0;
  }

  if (options.command === "check") {
    const drift = collectDrift(options.root, current);
    if (drift.length === 0) {
      process.stdout.write(`${version} 一致（真源 ${SOURCE_FILE}）。\n`);
      return 0;
    }
    process.stdout.write(`版本漂移（真源 ${version}）：\n${drift.map((line) => `  - ${line}`).join("\n")}\n`);
    process.stdout.write("运行 node scripts/version.mjs sync 修复。\n");
    return 1;
  }

  if (options.command === "bump") {
    const next = nextVersion(current, options);
    writeSourceVersion(options.root, next);
    const changed = syncTargets(options.root, next);
    const nextLabel = formatVersion(next);
    process.stdout.write(`${version} → ${nextLabel}\n`);
    if (changed.length > 0) {
      process.stdout.write(`${changed.map((line) => `  - ${line}`).join("\n")}\n`);
    }
    return 0;
  }

  process.stdout.write(`未知命令：${options.command}\n\n${HELP}`);
  return 1;
}

try {
  process.exitCode = main();
} catch (error) {
  process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
  process.exitCode = 1;
}
