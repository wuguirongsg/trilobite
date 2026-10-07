/** 宿主装饰层：抽象图形背景（多边形渐变 + 阿基米德螺旋）。
 *
 * **架构红线**：A2UI 的 JSON 里永远不出现样式或图形指令——模型只说"要一张卡片"，
 * 画什么、怎么画由宿主按主题档决定（设计文档 §2：不让模型写 HTML/CSS）。
 * 因此这里是纯粹的表现层：随渲染器打包，模型完全看不见也控制不了。
 *
 * 图形全部由 CSS 变量取色（`--a2ui-art-*`，见 recipes.css），所以 10 套主题包
 * 各自会得到自己的色调，不需要为每个包画一份图。
 */
import type { ReactNode } from "react";
import { useId } from "react";
import type { A2uiStyleProfile } from "./themes/recipes";

/** 阿基米德螺旋 r = a + bθ（构建期算好，运行时零计算） */
const SPIRAL_WIDE =
  "M 340 104 L 341 105 L 341 105 L 342 106 L 342 108 L 343 109 L 343 110 L 342 112 L 342 113 L 341 114 L 340 116 L 338 117 L 337 118 L 335 119 L 333 119 L 331 120 L 329 120 L 326 119 L 324 119 L 322 118 L 319 116 L 317 114 L 315 112 L 314 110 L 312 107 L 311 104 L 311 101 L 310 97 L 311 94 L 311 90 L 313 87 L 314 84 L 317 80 L 319 78 L 322 75 L 326 73 L 330 71 L 334 69 L 338 69 L 343 68 L 347 69 L 352 70 L 357 71 L 361 73 L 366 76 L 369 80 L 373 84 L 376 88 L 378 93 L 380 98 L 381 104 L 382 110 L 382 116 L 381 122 L 379 128 L 376 133 L 373 139 L 369 144 L 364 148 L 359 152 L 353 155 L 346 158 L 339 159 L 332 160 L 325 160 L 318 159 L 311 157 L 304 154 L 298 151 L 291 146 L 286 140 L 281 134 L 277 127 L 273 120 L 271 112 L 270 104 L 269 96 L 270 87 L 272 79 L 275 71 L 279 63 L 284 55 L 290 49 L 297 43 L 305 37 L 313 33 L 322 30 L 331 28 L 341 27 L 351 28 L 360 29 L 370 32 L 379 36 L 388 41 L 396 48 L 403 55 L 409 64 L 415 73 L 419 83 L 421 93 L 423 104 L 423 115 L 422 126 L 419 137 L 415 147 L 410 158 L 403 167 L 395 175 L 386 183 L 376 189 L 365 195 L 354 198 L 342 201 L 330 202 L 318 201 L 305 199 L 293 195 L 282 189 L 271 182 L 261 174 L 252 165 L 245 154 L 238 143 L 233 130 L 230 117 L 228 104 L 228 90 L 230 77 L 234 63 L 239 51 L 246 38 L 254 27 L 264 17 L 275 7 L 287 -0 L 300 -6 L 314 -11 L 329 -13 L 343 -14 L 358 -13 L 373 -10 L 387 -5 L 401 1 L 414 10 L 426 20 L 437 31 L 446 44 L 453 58 L 459 72 L 463 88 L 464 104";
const SPIRAL_TIGHT =
  "M 77 52 L 78 52 L 78 53 L 79 54 L 79 55 L 79 56 L 79 57 L 79 58 L 79 59 L 78 60 L 77 61 L 76 62 L 75 63 L 73 64 L 72 64 L 70 65 L 68 65 L 66 64 L 64 64 L 62 63 L 61 62 L 59 60 L 57 59 L 56 57 L 55 54 L 54 52 L 54 49 L 53 47 L 54 44 L 54 41 L 55 38 L 56 36 L 58 33 L 60 31 L 63 28 L 66 27 L 69 25 L 72 24 L 76 23 L 80 23 L 83 23 L 87 24 L 91 25 L 95 27 L 98 30 L 101 32 L 104 36 L 106 39 L 108 43 L 110 47 L 111 52 L 111 57 L 111 62 L 110 66 L 109 71 L 107 76 L 104 80 L 101 84 L 97 88 L 92 91 L 88 94 L 82 96 L 77 97 L 71 98 L 65 98 L 59 97 L 54 95 L 48 93 L 43 90 L 38 86 L 33 82 L 29 77 L 26 71 L 23 65 L 21 59 L 20 52 L 20 45 L 20 38 L 22 31 L 24 25 L 28 18 L 32 12 L 37 7 L 42 2 L 48 -2 L 55 -6 L 63 -8 L 70 -10 L 78 -11 L 86 -10 L 94 -9 L 102 -7 L 109 -3 L 116 1 L 123 6 L 129 12 L 134 19 L 138 27 L 141 35 L 144 43 L 145 52";

export function A2uiStageArt({ profile }: { profile: A2uiStyleProfile }): ReactNode {
  const id = useId().replace(/:/g, "");
  const soft = `${id}-soft`;
  const vivid = `${id}-vivid`;
  const mesh = `${id}-mesh`;

  return (
    <>
    <div className="a2ui-stage-art" aria-hidden>
      <svg className="a2ui-stage-art-svg" viewBox="0 0 400 220" preserveAspectRatio="none" focusable="false">
        <defs>
          <linearGradient id={soft} x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="var(--a2ui-art-a)" />
            <stop offset="100%" stopColor="var(--a2ui-art-b)" />
          </linearGradient>
          <linearGradient id={vivid} x1="0" y1="1" x2="1" y2="0">
            <stop offset="0%" stopColor="var(--a2ui-art-b)" />
            <stop offset="55%" stopColor="var(--a2ui-art-a)" />
            <stop offset="100%" stopColor="var(--a2ui-art-c)" />
          </linearGradient>
          <pattern id={mesh} width="26" height="26" patternUnits="userSpaceOnUse">
            <path d="M26 0H0V26" fill="none" stroke="var(--a2ui-art-line)" strokeWidth="1" />
          </pattern>
        </defs>

        {profile === "technical" ? (
          <>
            <rect x="0" y="0" width="400" height="220" fill={`url(#${mesh})`} opacity="0.5" />
            <polygon points="248,0 400,0 400,168 300,220 196,140" fill={`url(#${soft})`} opacity="0.55" />
            <path d={SPIRAL_TIGHT} fill="none" stroke="var(--a2ui-art-line)" strokeWidth="1.2" opacity="0.85" />
            <path d={SPIRAL_WIDE} fill="none" stroke="var(--a2ui-art-line)" strokeWidth="0.9" opacity="0.5" />
          </>
        ) : null}

        {profile === "editorial" ? (
          <>
            <polygon points="0,0 210,0 120,220 0,220" fill={`url(#${soft})`} opacity="0.5" />
            <polygon points="228,220 400,54 400,220" fill={`url(#${vivid})`} opacity="0.34" />
            <path d={SPIRAL_WIDE} fill="none" stroke="var(--a2ui-art-line)" strokeWidth="0.9" opacity="0.6" />
            <g stroke="var(--a2ui-art-line)" strokeWidth="0.7" opacity="0.4">
              <path d="M18 196h150" />
              <path d="M26 206h104" />
            </g>
          </>
        ) : null}

        {profile === "playful" ? (
          <>
            <polygon points="0,132 118,18 226,132 118,220" fill={`url(#${vivid})`} opacity="0.6" />
            <polygon points="246,20 372,74 330,206 210,150" fill={`url(#${soft})`} opacity="0.5" />
            <circle cx="352" cy="34" r="26" fill="var(--a2ui-art-c)" opacity="0.5" />
            <path d={SPIRAL_WIDE} fill="none" stroke="var(--a2ui-art-line)" strokeWidth="1.1" opacity="0.7" />
          </>
        ) : null}

        {profile === "neutral" || !profile ? (
          <>
            <polygon points="0,0 176,0 92,220 0,220" fill={`url(#${soft})`} opacity="0.42" />
            <polygon points="252,0 400,0 400,140 296,220" fill={`url(#${vivid})`} opacity="0.3" />
            <path d={SPIRAL_WIDE} fill="none" stroke="var(--a2ui-art-line)" strokeWidth="0.9" opacity="0.55" />
          </>
        ) : null}
      </svg>
    </div>
    {/* 玻璃上方的清晰装饰：磨砂会把背景层糊成色晕，所以另放一层轮廓线在
        不压正文的一角（右下），让"多边形 / 螺旋"这些几何形状真的看得出来。 */}
    <div className="a2ui-stage-art-crisp" aria-hidden>
      <svg viewBox="0 0 220 220" focusable="false">
        <path d={SPIRAL_TIGHT} fill="none" stroke="var(--a2ui-art-line-strong)" strokeWidth="1.4" />
        <polygon
          points="18,182 96,60 196,120 132,208"
          fill="none"
          stroke="var(--a2ui-art-line-strong)"
          strokeWidth="1.2"
        />
      </svg>
    </div>
    </>
  );
}
