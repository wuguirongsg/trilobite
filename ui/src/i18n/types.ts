// Generated from zh-CN.json — provides strong typing for all translation keys.
// Adding a new key to zh-CN.json without a corresponding entry in en-US.json
// will be caught by the runtime assert in i18n/index.ts.
import zhCN from "./locales/zh-CN.json";

type FlattenKeys<T, Prefix extends string = ""> = {
  [K in keyof T & string]: T[K] extends string
    ? `${Prefix}${K}`
    : T[K] extends object
    ? FlattenKeys<T[K], `${Prefix}${K}.`>
    : never;
}[keyof T & string];

export type I18nKey = FlattenKeys<typeof zhCN>;export type Locale =
  | "zh-CN"
  | "zh-TW"
  | "en-US"
  | "es-ES"
  | "fr-FR"
  | "de-DE"
  | "pt-BR"
  | "ja-JP"
  | "ru-RU";

