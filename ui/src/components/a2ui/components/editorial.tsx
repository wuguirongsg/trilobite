/** 资讯条目：把标题、摘要、来源、时间、原文与真实配图绑定成一个语义单元。 */

import { useState } from "react";
import type { ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import type { A2uiNodeProps } from "../catalog";
import { safeLabel } from "../surfaceModel";
import { SHAPE, TEXT } from "../tokens";

function safeWebUrl(value: unknown): string {
  if (typeof value !== "string" || /\s/.test(value)) return "";
  try {
    const parsed = new URL(value);
    if (!(["http:", "https:"].includes(parsed.protocol)
      && parsed.hostname.includes(".")
      && ![".local", ".localhost", ".internal"].some((suffix) => parsed.hostname.endsWith(suffix))
      && !/^\d+(?:\.\d+){3}$/.test(parsed.hostname)
      && !parsed.username && !parsed.password)) {
      return "";
    }
    return parsed.href;
  } catch {
    return "";
  }
}

function displayNewsTime(value: string): { label: string; dateTime?: string } {
  if (!value) return { label: "时间未标注" };

  const dateOnly = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (dateOnly) {
    const year = Number(dateOnly[1]);
    const month = Number(dateOnly[2]);
    const day = Number(dateOnly[3]);
    const checked = new Date(Date.UTC(year, month - 1, day));
    if (checked.getUTCFullYear() === year && checked.getUTCMonth() === month - 1 && checked.getUTCDate() === day) {
      return { label: `${year}年${month}月${day}日`, dateTime: value };
    }
  }

  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value)) {
    const parsed = new Date(value);
    if (!Number.isNaN(parsed.getTime())) {
      const parts = Object.fromEntries(new Intl.DateTimeFormat("zh-CN", {
        year: "numeric", month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
      }).formatToParts(parsed).map((part) => [part.type, part.value]));
      return {
        label: `${parts.year}年${parts.month}月${parts.day}日 ${parts.hour}:${parts.minute}`,
        dateTime: value,
      };
    }
  }

  return { label: value };
}

export function A2uiNewsItem({ props }: A2uiNodeProps): ReactNode {
  const headline = safeLabel(props.headline, 160);
  const summary = safeLabel(props.summary, 400);
  const source = safeLabel(props.source, 80);
  const category = safeLabel(props.category, 40);
  const rawTime = safeLabel(props.time, 40);
  const time = displayNewsTime(rawTime);
  const url = safeWebUrl(props.url);
  const imageUrl = safeWebUrl(props.imageUrl);
  const imageAlt = safeLabel(props.imageAlt, 160);
  const lead = props.prominence === "lead";
  const [imageFailed, setImageFailed] = useState(false);
  const hasImage = Boolean(imageUrl && !imageFailed);
  if (!headline || !summary || !source || !url) return null;

  return (
    <article className={`${lead ? `a2ui-news-lead ${SHAPE.l} bg-surface-container p-4` : "a2ui-news-row py-2"} ${hasImage ? "a2ui-news-has-image" : ""} min-w-0`}>
      <div className="flex min-w-0 flex-col gap-1.5">
        {category ? <span className={`a2ui-news-category ${TEXT.label.m} text-on-surface-variant`}>{category}</span> : null}
        {lead ? (
          <h3 className={`a2ui-news-headline m-0 ${TEXT.headline.m} text-on-surface`}>{headline}</h3>
        ) : (
          <h4 className={`a2ui-news-headline m-0 ${TEXT.title.m} text-on-surface`}>{headline}</h4>
        )}
        <p className={`a2ui-news-summary m-0 ${TEXT.body.m} text-on-surface-variant`}>{summary}</p>
        <div className={`a2ui-news-meta mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 ${TEXT.label.m} text-on-surface-variant`}>
          <span>{source}</span>
          <span aria-hidden>·</span>
          {time.dateTime ? <time dateTime={time.dateTime} title={rawTime}>{time.label}</time> : <span>{time.label}</span>}
          <span aria-hidden>·</span>
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            className="a2ui-news-link inline-flex items-center gap-1 text-primary underline-offset-2 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary"
            aria-label={`阅读原文：${headline}（${source}）`}
          >
            阅读原文 <ExternalLink className="h-3 w-3" aria-hidden />
          </a>
        </div>
      </div>
      {hasImage ? (
        <img
          src={imageUrl}
          alt={imageAlt}
          className={`a2ui-news-image ${SHAPE.m} bg-surface-container-high object-cover`}
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setImageFailed(true)}
        />
      ) : null}
    </article>
  );
}
