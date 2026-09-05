const STABLE_CARD_TINT_CLASSES = [
  "bg-[#e1f3ef] hover:bg-[#d5ece6]",
  "bg-[#e8effb] hover:bg-[#dce7f7]",
  "bg-[#f5ebf6] hover:bg-[#eedff0]",
  "bg-[#fff1df] hover:bg-[#fae6cc]",
  "bg-[#eaf3dd] hover:bg-[#deebcc]",
  "bg-[#f8e8e6] hover:bg-[#f2dbd7]",
];

export function getStableCardTintClass(id: string): string {
  let hash = 0;
  for (let index = 0; index < id.length; index += 1) {
    hash = (hash * 31 + id.charCodeAt(index)) | 0;
  }
  return STABLE_CARD_TINT_CLASSES[Math.abs(hash) % STABLE_CARD_TINT_CLASSES.length];
}
